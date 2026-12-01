"""Authenticated reference gateway and lifetime of the durable coordinator."""

from contextlib import asynccontextmanager
import hmac
import json
import logging
from threading import Event, Thread
from time import monotonic

from fastapi import Depends, Header, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse

from services.common import api, read_document, secret
from services.contracts import ContractError, SCHEMAS, check
from services.distributed.wire import now, validate_text
from ump.ai import ClientError

from . import engine, knowledge, planning, store
from .providers import configured_router

LOG = logging.getLogger("ump.cognitive")


def coordinated(stop):
    router = configured_router()
    next_cleanup = 0
    while not stop.is_set():
        try:
            if monotonic() >= next_cleanup:
                store.cleanup()
                next_cleanup = monotonic() + 60
            if not engine.tick(router):
                stop.wait(0.15)
        except Exception:
            LOG.exception("Cognitive coordinator step interrupted")
            stop.wait(0.5)


@asynccontextmanager
async def lifespan(app):
    stop = Event()
    worker = Thread(target=coordinated, args=(stop,), name="cognitive-coordinator", daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join(timeout=1)


app = api("UMP Cognitive Gateway", lifespan=lifespan)


@app.exception_handler(ClientError)
async def upstream_error(request, exc):
    status = exc.status if exc.status in {404, 409, 422, 429} else 503
    return JSONResponse({"detail": "Scoped upstream operation unavailable"}, status_code=status)


def owner(authorization: str = Header(default="")):
    if not authorization.startswith("Bearer ") or len(authorization) > 128:
        raise HTTPException(401, "Cognitive credentials required")
    token = authorization[7:].encode()
    for name, candidate in json.loads(secret("cognitive/clients.json")).items():
        if hmac.compare_digest(candidate.encode(), token):
            return name
    raise HTTPException(401, "Invalid cognitive credentials")


async def body(document: dict = Depends(read_document)):
    try:
        validate_text(document)
    except ValueError as exc:
        raise ContractError(str(exc)) from exc
    return document


def view(row):
    result = {key: row[key] for key in ("state", "deadline", "created_at", "updated_at", "budget", "meter",
                                        "objective", "decision", "model", "evaluation", "response", "approval", "reused")}
    result.update(request_id=str(row["id"]), session_id=str(row["session_id"]), correlation_id=str(row["correlation_id"]))
    if row["plan"]:
        plan = row["plan"]
        result["plan"] = plan | {"workflow": plan["workflow"] | {
            "tasks": [{key: value for key, value in task.items() if key != "payload"}
                      for task in plan["workflow"]["tasks"]]
        }}
    return result


@app.get("/healthz")
def health():
    with store.open_db() as db:
        db.execute("SELECT id FROM cognitive.requests LIMIT 1")
    return {"status": "ok"}


@app.get("/v1/openapi.json")
def openapi(principal=Depends(owner)):
    return app.openapi()


@app.post("/v1/cognitive/requests", status_code=202)
def submit(document=Depends(body), principal=Depends(owner)):
    return view(store.create(principal, document))


@app.get("/v1/cognitive/requests/{request_id}")
def status(request_id: str, principal=Depends(owner)):
    with store.open_db() as db:
        return view(store.owned(db, principal, request_id))


@app.get("/v1/cognitive/sessions/{session_id}")
def session(session_id: str, principal=Depends(owner)):
    check("uuid", session_id)
    with store.open_db() as db:
        rows = db.execute("""SELECT * FROM cognitive.requests WHERE owner=%s AND session_id=%s
                            ORDER BY created_at DESC LIMIT 32""", (principal, session_id)).fetchall()
        return {"session_id": session_id, "requests": [view(row) for row in rows]}


@app.post("/v1/cognitive/requests/{request_id}/cancel", status_code=202)
def cancel(request_id: str, principal=Depends(owner)):
    with store.open_db() as db:
        row = store.owned(db, principal, request_id, lock=True)
        if row["state"] not in store.TERMINAL:
            store.update(db, row, cancel_requested=True, next_tick=now())
        return view(row)


@app.post("/v1/cognitive/requests/{request_id}/clarify", status_code=202)
def clarify(request_id: str, document=Depends(body), principal=Depends(owner)):
    fields = {"user_input", "document_id", "document_text", "knowledge_query"}
    if not document or document.keys() - fields:
        raise HTTPException(422, "Supply intent or source clarification")
    with store.open_db() as db:
        row = store.owned(db, principal, request_id, lock=True)
        if row["state"] != "WAITING_CLARIFICATION" or row["cancel_requested"] or row["deadline"] <= now():
            raise HTTPException(409, "Request does not accept clarification")
        revised = {key: val for key, val in row["document"].items() if key != "resolved_text"}
        if "document_id" in document:
            revised.pop("document_text", None)
        if "document_text" in document:
            revised.pop("document_id", None)
        revised.update(document)
        check("cognitive-request", revised)
        if "document_id" in revised and "document_text" in revised:
            raise HTTPException(422, "Select one source")
        if source_id := revised.get("document_id"):
            knowledge.read_source(db, principal, source_id)
        store.transition(db, row, "INTERPRETING", document=revised)
        return view(row)


@app.get("/v1/cognitive/requests/{request_id}/approval")
def approval(request_id: str, principal=Depends(owner)):
    with store.open_db() as db:
        row = store.owned(db, principal, request_id)
        return {"approval": row["approval"]}


@app.get("/v1/cognitive/requests/{request_id}/budget")
def budget(request_id: str, principal=Depends(owner)):
    with store.open_db() as db:
        row = store.owned(db, principal, request_id)
        return {key: row[key] for key in ("budget", "meter", "deadline")}


def timeline(principal, request_id, after):
    with store.open_db() as db:
        row = store.owned(db, principal, request_id)
        events = db.execute("""SELECT sequence,envelope FROM cognitive.events WHERE owner=%s AND request_id=%s
                               AND sequence>%s ORDER BY sequence LIMIT 100""",
                            (principal, request_id, after)).fetchall()
        return events, row["state"] in store.TERMINAL


@app.get("/v1/cognitive/requests/{request_id}/events")
def events(request_id: str, after: int = 0, stream: bool = False, principal=Depends(owner)):
    if not 0 <= after < 2**63:
        raise HTTPException(422, "Invalid event cursor")
    records, terminal = timeline(principal, request_id, after)
    if not stream:
        return {"events": records, "terminal": terminal}

    def frames():
        cursor = after
        for item in records:
            cursor = item["sequence"]
            yield f"id: {cursor}\nevent: {item['envelope']['message_type']}\ndata: {json.dumps(item['envelope'])}\n\n"
        end = monotonic() + 10
        wait = Event()
        while not terminal and monotonic() < end:
            wait.wait(0.5)
            new, done = timeline(principal, request_id, cursor)
            for item in new:
                cursor = item["sequence"]
                yield f"id: {cursor}\nevent: {item['envelope']['message_type']}\ndata: {json.dumps(item['envelope'])}\n\n"
            if done:
                break

    return StreamingResponse(frames(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


@app.get("/v1/cognitive/requests/{request_id}/artifacts")
def artifacts(request_id: str, principal=Depends(owner)):
    with store.open_db() as db:
        row = store.owned(db, principal, request_id)
        return {"artifacts": (row["response"] or {}).get("artifacts", {})}


@app.get("/v1/cognitive/requests/{request_id}/artifacts/{task_id}")
def artifact(request_id: str, task_id: str, principal=Depends(owner)):
    with store.open_db() as db:
        row = store.owned(db, principal, request_id)
        reference = ((row["response"] or {}).get("artifacts") or {}).get(task_id)
    if not reference:
        raise HTTPException(404, "Artifact unavailable")
    return engine.ump_client(principal).artifact(reference)


@app.get("/v1/cognitive/contracts/{name}")
def contract(name: str, principal=Depends(owner)):
    approved = {item[key] for item in planning.CATALOGUE.values() for key in ("input_schema", "output_schema")}
    schema = SCHEMAS.get(name)
    if not schema or not (name.startswith("cognitive-") or schema["$id"] in approved):
        raise HTTPException(404, "Unknown cognitive contract")
    return schema


@app.get("/v1/cognitive/capabilities")
def capabilities(principal=Depends(owner)):
    client = engine.ump_client(principal)
    models = configured_router().providers
    return {"providers": sorted(models),
            "provider_capabilities": {name: {"operations": sorted(provider.operations), "locality": provider.locality,
                                             "context_tokens": provider.context_tokens}
                                      for name, provider in sorted(models.items())},
            "capabilities": [{"capability": name, "input_schema": item["input_schema"], "output_schema": item["output_schema"],
                              "available": client.capability(name) is not None}
                             for name, item in sorted(planning.CATALOGUE.items())]}


@app.get("/v1/cognitive/metrics")
def metrics(principal=Depends(owner)):
    with store.open_db() as db:
        rows = db.execute("""
            SELECT state, count(*) AS requests,
                   sum((meter->>'model_calls')::int) AS model_calls,
                   sum((meter->>'rag_queries')::int) AS rag_queries,
                   sum((meter->>'workflows')::int) AS workflows,
                   sum((meter->>'replans')::int) AS replans
            FROM cognitive.requests WHERE owner=%s GROUP BY state ORDER BY state
        """, (principal,)).fetchall()
        return {"states": rows}


@app.post("/v1/knowledge/documents", status_code=201)
def ingest(document=Depends(body), principal=Depends(owner)):
    return knowledge.ingest(principal, document)


@app.get("/v1/knowledge/documents/{document_id}")
def read_source(document_id: str, principal=Depends(owner)):
    check("uuid", document_id)
    with store.open_db() as db:
        return knowledge.read_source(db, principal, document_id)


@app.delete("/v1/knowledge/documents/{document_id}", status_code=204)
def delete_source(document_id: str, principal=Depends(owner)):
    knowledge.document_delete(principal, document_id)


@app.post("/v1/knowledge/search")
def search(document=Depends(body), principal=Depends(owner)):
    query = document.get("query")
    if document.keys() != {"query"} or not isinstance(query, str) or not query.strip() or len(query) > 200:
        raise HTTPException(422, "Supply a bounded text query")
    with store.open_db() as db:
        matches = knowledge.retrieve(db, principal, query)
        store.event(db, principal, "knowledge.retrieved", state="retrieved")
        return {"matches": matches}


@app.post("/v1/memory")
def remember(document=Depends(body), principal=Depends(owner)):
    return knowledge.remember(principal, document)


@app.get("/v1/memory")
def memory(principal=Depends(owner)):
    return {"memories": knowledge.memories(principal)}


@app.delete("/v1/memory/{memory_id}", status_code=204)
def forget(memory_id: str, principal=Depends(owner)):
    knowledge.forget(principal, memory_id)


from .interop import attach

attach(app, owner=owner, body=body, view=view, cancel=cancel)
