"""Translate a supported objective into a contract-checked pure workflow."""

from uuid import uuid5

from services.contracts import ContractError, SCHEMAS, check
from services.distributed.wire import now, stamp
from services.distributed.workflows import dag, validate_binding
from services.federation.model import CLASSIFICATION, PROXY
from services.workers.sample import SERVICES, manifest, schema

FACTORY_CAPABILITY = "factory.statistics"
STATISTICS = SCHEMAS["factory-statistics"]["$id"]
REPORT = SCHEMAS["cognitive-analysis"]["$id"]
NORMALIZER = manifest("normalizer", "empty", "text", {"source": "text"}) | {"capability": "sample.normalize-text"}
REPORTER = manifest("cognitive-reporter", "empty", "summary", {}) | {
    "output_schema": REPORT, "dependencies": {"statistics": STATISTICS, "label": schema("label")},
}
FACTORY = {"capability": FACTORY_CAPABILITY, "input_schema": schema("empty"),
           "output_schema": STATISTICS, "dependencies": {"source": schema("text")}, "idempotency": "pure"}
CATALOGUE = {item["capability"]: item for item, _ in SERVICES.values() if item["service_id"] != "echo"}
CATALOGUE.update({item["capability"]: item for item in (NORMALIZER, REPORTER, FACTORY, *PROXY.values())})
CRITERIA = ["contracts", "complete", "correct", "pinned-bindings"]
SIGNATURE = ("capability", "service_id", "service_version", "input_schema", "output_schema",
             "dependencies", "idempotency", "image_digest")


class PlanRejected(ContractError):
    pass


def record_id(request, scope):
    return str(uuid5(request["id"], scope))


def make_objective(row):
    items = (
        ("extract-document", "Extract and normalize the source text", "normalized-text", []),
        ("analyze-document", "Calculate statistics and classify the document", "document-analysis", ["extract-document"]),
        ("produce-report", "Assemble a verified report", "document-report", ["analyze-document"]),
    )
    root_id = record_id(row, "objective")
    common = {"priority": 1, "acceptance_criteria": CRITERIA, "constraints": ["pure-only", "owner-scope"],
              "status": "PENDING", "evaluation_history": []}
    children = [common | {"objective_id": record_id(row, key), "parent_objective_id": root_id,
                          "description": description, "dependencies": [record_id(row, name) for name in after],
                          "expected_result": result} for key, description, result, after in items]
    root = common | {"objective_id": root_id, "description": "Deliver a verified document analysis",
                     "dependencies": [children[-1]["objective_id"]], "expected_result": "document-report"}
    root["children"] = children
    check("cognitive-objective", root)
    return root


def topology(depth):
    detailed = depth == "detailed"
    federated = depth == "federated"
    source = "normalize" if detailed or federated else "extract"
    steps = [("extract", "sample.extractor", {})]
    if detailed or federated:
        steps.append(("normalize", "sample.normalize-text", {"source": "extract"}))
    steps.extend([
        ("analyze", FACTORY_CAPABILITY if detailed else ("remote.analyzer" if federated else "sample.analyzer"), {"source": source}),
        ("classify", ("remote.classifier" if federated else "sample.classifier"), {"source": source}),
        ("report", "sample.cognitive-reporter" if detailed else "sample.aggregator",
         {"statistics" if detailed else "analysis": "analyze", "label": "classify"}),
    ])
    return steps


def decide(row, evidence):
    depth = row["document"]["analysis_depth"]
    decision = {"decision_id": record_id(row, "decision"), "objective_id": row["objective"]["objective_id"],
                "proposed_strategy": depth, "assumptions": ["synthetic-text-contract"],
                "evidence_references": [ref["source_reference"] for ref in evidence],
                "required_capabilities": [name for _, name, _ in topology(depth)],
                "alternatives": ["standard"] if depth == "detailed" else [],
                "estimated_cost": 0, "estimated_risk": "low", "uncertainty": "bounded",
                "acceptance_criteria": CRITERIA}
    check("cognitive-decision", decision)
    return decision


def signature(binding):
    return {key: binding[key] for key in SIGNATURE if key in binding}


def discover(client, depth):
    bindings = {}
    for task_id, name, _ in topology(depth):
        reference = CATALOGUE[name]
        expected = ({"service": reference["service_id"], "version": reference["service_version"]}
                    if name != FACTORY_CAPABILITY else {})
        bindings[task_id] = client.capability(name, **expected)
    return bindings


def procedure_steps(depth):
    return [{"task_id": task_id, "capability": name, "dependencies": deps} for task_id, name, deps in topology(depth)]


def propose(row, bindings, steps=None):
    tasks = []
    steps = procedure_steps(row["document"]["analysis_depth"]) if steps is None else steps
    for step in steps:
        task_id, name, dependencies = step["task_id"], step["capability"], step["dependencies"]
        task = {"task_id": task_id, "capability": name, "dependencies": dependencies, "timeout_seconds": 12, "max_attempts": 1,
                "payload": {"text": row["document"]["resolved_text"]} if task_id == "extract" else {}}
        if name.startswith("remote."):
            task.update(payload={"classification": CLASSIFICATION}, timeout_seconds=45)
        if binding := bindings[task_id]:
            task.update(target_service=binding["service_id"], service_version=binding["service_version"])
        tasks.append(task)
    revision = row["revision"]
    return {"plan_id": record_id(row, f"plan:{revision}"), "plan_version": revision + 1,
            "session_id": str(row["session_id"]), "objective_id": row["objective"]["objective_id"],
            "workflow": {"workflow_id": record_id(row, f"workflow:{revision}"), "correlation_id": str(row["correlation_id"]),
                         "trace_context": {"traceparent": f"00-{row['correlation_id'].hex}-{row['id'].hex[:14]}{revision + 1:02x}-01"},
                         "timeout_seconds": max(2, min(300, int((row["deadline"] - now()).total_seconds()))), "tasks": tasks},
            "expected_artifacts": [task["task_id"] for task in tasks], "execution_policy": "pure-only", "estimated_cost": 0,
            "expiration": stamp(row["deadline"]), "resource_budget": row["budget"], "required_permissions": []}


def validate(plan, bindings, depth, *, provision):
    check("cognitive-plan", plan)
    tasks = dag(plan["workflow"])
    expected_tasks = {key: (name, deps) for key, name, deps in topology(depth)}
    if plan["required_permissions"] or plan["execution_policy"] != "pure-only":
        raise PlanRejected("permissions-denied")
    if len(tasks) > plan["resource_budget"]["tasks"]:
        raise PlanRejected("task-budget-exhausted")
    if tasks.keys() != expected_tasks.keys() or set(plan["expected_artifacts"]) != tasks.keys():
        raise PlanRejected("unexpected-topology")
    contracts = {}
    pins = {}
    for key, task in tasks.items():
        name, dependencies = expected_tasks[key]
        if (task["capability"], task["dependencies"]) != (name, dependencies):
            raise PlanRejected("unexpected-capability")
        approved = CATALOGUE[name]
        binding = bindings[key]
        if binding is None:
            if name != FACTORY_CAPABILITY or not provision:
                raise PlanRejected("capability-unavailable")
            if "target_service" in task or "service_version" in task:
                raise PlanRejected("unexpected-binding")
            binding = approved
        elif (task.get("target_service"), task.get("service_version")) != (binding["service_id"], binding["service_version"]):
            raise PlanRejected("unexpected-binding")
        if any(binding.get(field) != value for field, value in approved.items()):
            raise PlanRejected("incompatible-binding")
        if name == FACTORY_CAPABILITY and bindings[key] and not binding.get("image_digest"):
            raise PlanRejected("missing-image-pin")
        validate_binding(task, binding, contracts)
        contracts[key] = binding
        pins[key] = signature(binding)
    return pins
