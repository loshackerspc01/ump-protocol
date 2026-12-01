"""Lease-backed orchestration. Runtime remains authoritative for execution."""

from dataclasses import asdict
import logging
import os
from time import monotonic

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from services.common import secret
from services.contracts import ContractError
from services.distributed.wire import now, stamp
from ump.ai import ClientError, UMPClient

from . import evaluation, knowledge, planning, store
from .providers import ProviderError, intent_for

LOG = logging.getLogger("ump.cognitive")
RUNTIME_TERMINAL = {"COMPLETED", "FAILED", "CANCELLED", "DEAD_LETTERED"}


def ump_client(owner):
    import json

    tokens = json.loads(secret("cognitive/upstream.json"))
    return UMPClient(tokens[owner], factory_enabled=os.environ.get("UMP_FACTORY") == "1")


def advance(snapshot, state, kind=None, **values):
    with store.open_db() as db:
        row = store.locked(db, snapshot)
        if row["cancel_requested"] or row["deadline"] <= now():
            return store.transition(db, row, row["state"], delay=0)
        store.transition(db, row, state, kind, **values)


def terminate(row, client, state, reason):
    if row["plan"]:
        try:
            client.cancel(row["plan"]["workflow"]["workflow_id"])
        except ClientError as exc:
            if exc.status != 404:
                raise
    with store.open_db() as db:
        current = store.locked(db, row)
        objective = current["objective"]
        if objective:
            status = "CANCELLED" if state == "CANCELLED" else "FAILED"
            objective = objective | {"status": status}
        store.transition(db, current, state, f"cognitive.{state.lower()}", reason=reason, objective=objective,
                         response={"reason": reason})


def interpret(row, router):
    document = row["document"]
    requested = document["provider"]
    fallback = document["allow_fallback"]
    privacy = document["privacy"]
    provider = router.pick(requested, privacy, allow_fallback=fallback)
    selected = provider.name
    while True:
        with store.open_db() as db:
            current = store.locked(db, row)
            budget = current["budget"]
            meter = current["meter"].copy()
            if current["cancel_requested"] or current["deadline"] <= now():
                store.transition(db, current, current["state"], delay=0)
                return
            if meter["model_calls"] >= budget["model_calls"]:
                raise ProviderError("model-budget-exhausted")
            if provider.locality == "remote" and budget["cost_micros"] < int(os.environ.get("UMP_EXTERNAL_CALL_MICROS", "1")) + meter["estimated_cost_micros"]:
                raise ProviderError("cost-budget-exhausted")
            if provider.name != "deterministic" and (current["deadline"] - now()).total_seconds() < 38:
                raise ProviderError("inference-deadline")
            context = min(provider.context_tokens, budget["input_tokens"] - meter["input_reserved"])
            output = min(64, budget["output_tokens"] - meter["output_reserved"])
            if provider.name != "deterministic":
                if context < len(document["user_input"].encode()) + 384 or output < 16:
                    raise ProviderError("token-budget-exhausted")
                meter["input_reserved"] += context
                meter["output_reserved"] += output
            if provider.locality == "remote":
                meter["estimated_cost_micros"] += int(os.environ.get("UMP_EXTERNAL_CALL_MICROS", "1"))
            meter["model_calls"] += 1
            store.update(db, current, meter=meter)
        try:
            result = provider.interpret(document["user_input"], input_limit=context, output_limit=output)
        except ProviderError:
            if not fallback or provider.name == "deterministic":
                raise
            provider = router.pick("deterministic", privacy, allow_fallback=False)
            continue
        break
    meter["input_actual"] += result.input_tokens or 0
    meter["output_actual"] += result.output_tokens or 0
    model = asdict(result) | {"requested": requested, "selected": selected, "fallback": requested != result.provider}
    recognized = result.value["intent"] == intent_for(document["user_input"]) == "analyze_document"
    source = any(document.get(key, "").strip() for key in ("document_text", "document_id", "knowledge_query"))
    if not recognized or not source:
        advance(row, "WAITING_CLARIFICATION", "cognitive.clarification_required", model=model, meter=meter,
                reason="missing-source" if recognized else "ambiguous-intent")
    else:
        advance(row, "CONTEXT_RETRIEVAL", "cognitive.interpreted", objective=planning.make_objective(row),
                model=model, meter=meter, response=None)


def context(row):
    document = row["document"].copy()
    evidence = []
    meter = row["meter"].copy()
    with store.open_db() as db:
        current = store.locked(db, row)
        if current["cancel_requested"] or current["deadline"] <= now():
            return store.transition(db, current, current["state"], delay=0)
        matches = []
        if query := document.get("knowledge_query"):
            if meter["rag_queries"] >= row["budget"]["rag_queries"]:
                raise ProviderError("rag-budget-exhausted")
            meter["rag_queries"] += 1
            matches = knowledge.retrieve(db, row["owner"], query, limit=3)
            evidence = [{key: value for key, value in match.items() if key != "content"} for match in matches]
            store.event(db, row["owner"], "knowledge.retrieved", request=row, state="context_retrieval")
        source_id = document.get("document_id")
        text = document.get("document_text")
        if not source_id and not text and matches and matches[0]["relevance_score"] >= 0.15:
            source_id = matches[0]["document_id"]
        if source_id:
            source = knowledge.read_source(db, row["owner"], source_id)
            text = source["content"]
            evidence.insert(0, {"source_id": str(source["id"]), "source_reference": f"urn:ump:document:{source['id']}",
                                "access_policy": "owner-only", "content_hash": source["hash"], "timestamp": stamp(source["created_at"])})
        elif text:
            evidence.insert(0, {"source_reference": f"urn:ump:request:{row['id']}:inline", "access_policy": "owner-only",
                                "content_hash": knowledge.sha256(text.encode()).hexdigest()})
        if not text or not text.strip():
            store.transition(db, current, "WAITING_CLARIFICATION", "cognitive.clarification_required",
                             reason="missing-source-evidence", meter=meter)
            return
        document["resolved_text"] = text
        decision = planning.decide(row, evidence)
        store.transition(db, current, "PLANNING", "cognitive.context_retrieved", document=document, evidence=evidence,
                         meter=meter, decision=decision)
        store.event(db, row["owner"], "cognitive.reasoning_completed", request=current, state="planning")


def plan_workflow(row, client):
    depth = row["document"]["analysis_depth"]
    if row["meter"]["workflows"] >= row["budget"]["workflows"]:
        raise ProviderError("workflow-budget-exhausted")
    bindings = planning.discover(client, depth)
    with store.open_db() as db:
        saved = knowledge.saved_procedure(db, row["owner"], depth)
    steps = planning.procedure_steps(depth)
    compatible = bool(saved and saved["body"].get("steps") == steps
                      and saved["body"].get("profile") == depth and saved["body"].get("plan_policy") == "pure-only"
                      and all(bindings.values())
                      and saved["body"].get("signature") == {key: planning.signature(binding) for key, binding in bindings.items()})
    plan = planning.propose(row, bindings, saved["body"]["steps"] if compatible else None)
    pins = planning.validate(plan, bindings, depth, provision=client.factory_enabled and row["document"]["allow_provision"])
    meter = row["meter"] | {"workflows": row["meter"]["workflows"] + 1}
    with store.open_db() as db:
        current = store.locked(db, row)
        if current["cancel_requested"] or current["deadline"] <= now():
            return store.transition(db, current, current["state"], delay=0)
        db.execute("""
            INSERT INTO cognitive.plans(request_id,revision,workflow_id,plan_id,signature) VALUES (%s,%s,%s,%s,%s)
        """, (row["id"], row["revision"], plan["workflow"]["workflow_id"], plan["plan_id"], Jsonb(pins)))
        store.transition(db, current, "SUBMITTING", "cognitive.plan_created", plan=plan,
                         plan_signature=pins, meter=meter, reused=compatible)
        store.event(db, row["owner"], "cognitive.plan_validated", request=current, state="submitting")
        if compatible:
            store.event(db, row["owner"], "procedure.reused", request=current, state="submitting")


def poll(row, client):
    workflow_id = row["plan"]["workflow"]["workflow_id"]
    status = client.status(workflow_id)
    if status["status"] in RUNTIME_TERMINAL:
        return advance(row, "EVALUATING")
    waiting = next((name for name, task in status["tasks"].items() if task["state"] == "WAITING_CAPABILITY"), None)
    if not waiting:
        return advance(row, "EXECUTING", delay=0.6)
    pending = client.pending_capability(workflow_id, waiting)
    approval = None
    if pending:
        validation = pending.get("validation", {})
        decision = pending.get("approval", {})
        approval = {"request_id": pending["request_id"], "state": pending["state"], "task_id": waiting,
                    "validated": validation.get("passed"), "granted": decision.get("granted"),
                    "image_digest": validation.get("image_digest")}
    requires_approval = approval and approval["validated"] and approval["granted"] is None
    state = "WAITING_APPROVAL" if requires_approval else "WAITING_CAPABILITY"
    event = f"cognitive.{state.lower()}" if state != row["state"] else None
    advance(row, state, event, approval=approval, delay=0.6)


def evaluate(row, client):
    state = client.status(row["plan"]["workflow"]["workflow_id"])
    record, artifacts, signature, report = evaluation.assess(row, state, client)
    objective = row["objective"] | {"evaluation_history": [*row["objective"]["evaluation_history"], record["evaluation_id"]]}
    with store.open_db() as db:
        current = store.locked(db, row)
        if current["cancel_requested"] or current["deadline"] <= now():
            return store.transition(db, current, current["state"], delay=0)
        store.event(db, row["owner"], "cognitive.evaluation_completed", request=current, state="evaluating",
                    reason=record["result_status"].lower())
        remaining = (current["deadline"] - now()).total_seconds()
        if evaluation.can_replan(row, record, remaining):
            meter = row["meter"] | {"replans": row["meter"]["replans"] + 1}
            return store.transition(db, current, "REPLANNING", "cognitive.replanning_requested", revision=row["revision"] + 1,
                                    evaluation=record, meter=meter, objective=objective)
        response = evaluation.response(row, report, artifacts)
        if record["result_status"] == "SUCCESS":
            terminal, result = "COMPLETED", "ACHIEVED"
            if row["document"]["retain_experience"]:
                knowledge.retain(db, current, record, signature, planning.procedure_steps(row["document"]["analysis_depth"]))
        elif record["result_status"] == "PARTIAL_SUCCESS":
            terminal, result = "PARTIALLY_COMPLETED", "PARTIAL"
        else:
            terminal, result = "FAILED", "FAILED"
        objective |= {"status": result, "children": [child | {"status": result} for child in objective["children"]]}
        store.event(db, row["owner"], "cognitive.response_generated", request=current, state="evaluating")
        store.transition(db, current, terminal, f"cognitive.{terminal.lower()}", objective=objective,
                         evaluation=record, response=response)


def run_step(row, router, client):
    if row["cancel_requested"]:
        return terminate(row, client, "CANCELLED", "requested-by-owner")
    if row["deadline"] <= now():
        return terminate(row, client, "EXPIRED", "deadline")
    match row["state"]:
        case "RECEIVED":
            advance(row, "INTERPRETING")
        case "INTERPRETING":
            interpret(row, router)
        case "CONTEXT_RETRIEVAL":
            context(row)
        case "PLANNING":
            plan_workflow(row, client)
        case "SUBMITTING":
            workflow = row["plan"]["workflow"]
            if client.submit(workflow) != workflow["workflow_id"]:
                raise ProviderError("workflow-id-mismatch")
            advance(row, "EXECUTING", "cognitive.execution_started")
        case "EXECUTING" | "WAITING_CAPABILITY" | "WAITING_APPROVAL":
            poll(row, client)
        case "EVALUATING":
            evaluate(row, client)
        case "REPLANNING":
            advance(row, "PLANNING", delay=0.3)


def tick(router):
    row = store.claim()
    if not row:
        return False
    client = ump_client(row["owner"])
    started = monotonic()
    try:
        run_step(row, router, client)
    except store.LostLease:
        pass
    except ClientError as exc:
        if exc.status in {429, 502, 503, 504}:
            with store.open_db() as db:
                current = store.locked(db, row)
                if (current["deadline"] - now()).total_seconds() > -60:
                    store.transition(db, current, current["state"], delay=1)
                else:
                    store.transition(db, current, "EXPIRED", "cognitive.expired", reason="runtime-unavailable")
        else:
            advance(row, "FAILED", "cognitive.failed", reason="ump-request-rejected", response={"reason": "ump-request-rejected"})
    except (ContractError, ProviderError, HTTPException) as exc:
        reason = str(exc) if isinstance(exc, (planning.PlanRejected, ProviderError)) else "contract-or-scope-rejected"
        if row["state"] == "PLANNING":
            with store.open_db() as db:
                current = store.locked(db, row)
                store.event(db, row["owner"], "cognitive.plan_rejected", request=current, state="planning", reason=reason)
        advance(row, "FAILED", "cognitive.failed", reason=reason, response={"reason": reason})
    LOG.debug("cognitive stage=%s elapsed_ms=%d", row["state"], round((monotonic() - started) * 1000))
    return True
