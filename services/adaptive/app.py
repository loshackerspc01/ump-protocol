"""Owner-scoped Adaptive Runtime administration and Studio-facing projections."""

import asyncio
from collections import Counter, defaultdict
from contextlib import asynccontextmanager
import json
from time import monotonic
from uuid import UUID, uuid5

from fastapi import Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse, StreamingResponse

from services.common import api, read_document, secret
from services.contracts import check
from services.distributed.auth import authenticate
from services.distributed.wire import now, stamp
from ump.ai import ClientError

from . import engine, model, store


@asynccontextmanager
async def lifetime(app):
    job = asyncio.create_task(engine.work())
    app.state.coordinator = job
    try:
        yield
    finally:
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)


app = api("UMP Adaptive Runtime", lifespan=lifetime)


@app.exception_handler(ClientError)
async def upstream_error(request, exc):
    return JSONResponse({"detail": "Scoped Runtime or Registry operation unavailable"}, status_code=503)


def owner(authorization: str = Header(default="")):
    return authenticate(authorization, json.loads(secret("adaptive/clients.json")))


def run_view(connection, row):
    telemetry = connection.execute("SELECT * FROM adaptive.telemetry WHERE workflow_id=%s",
                                   (row["source_workflow_id"] or row["id"],)).fetchone()
    plan = row["definition"]["plan"]
    reference = None
    if telemetry:
        reference = next((task["artifact"] for task in telemetry["tasks"] if task["task_id"] == "report"), None)
    return {"run_id": row["id"], "outcome": row["outcome"], "dataset": row["dataset"], "kind": row["kind"],
            "workflow_id": row["source_workflow_id"] or row["id"], "artifact": reference,
            "recomputed": not bool(row["source_workflow_id"]), "revision": plan["revision"],
            "proposal_id": row["proposal_id"], "duration_ms": telemetry["duration_ms"] if telemetry else None,
            "measured": bool(telemetry and not row["source_workflow_id"]), "dag": plan["tasks"]}


def experiment_view(connection, row):
    evaluation = connection.execute("SELECT report,evidence_digest,recorded_at FROM adaptive.evaluations WHERE experiment_id=%s",
                                    (row["id"],)).fetchone()
    runs = connection.execute("SELECT id,outcome,kind,dataset FROM adaptive.runs WHERE experiment_id=%s ORDER BY position",
                              (row["id"],)).fetchall()
    return {"experiment_id": row["id"], "state": row["state"], "deadline": row["deadline"], "policy_version": model.POLICY,
            "proposal_id": row["proposal_id"], "configuration": row["specification"], "evaluation": evaluation, "runs": runs}


@app.get("/healthz")
def health():
    if app.state.coordinator.done():
        raise HTTPException(503, "Coordinator unavailable")
    with store.db() as connection:
        connection.execute("SELECT 1 FROM adaptive.runs LIMIT 1")
    return {"status": "ok"}


@app.get("/v1/adaptive/openapi.json")
def openapi(principal=Depends(owner)):
    return app.openapi()


@app.post("/v1/adaptive/runs", status_code=202)
def launch(document=Depends(read_document), principal=Depends(owner)):
    row = store.create_run(principal, document)
    with store.db() as connection:
        return run_view(connection, row)


@app.get("/v1/adaptive/runs/{run_id}")
def run_status(run_id: UUID, principal=Depends(owner)):
    with store.db() as connection:
        return run_view(connection, store.scoped(connection, "runs", run_id, principal))


@app.get("/v1/adaptive/runs/{run_id}/report")
def run_report(run_id: UUID, principal=Depends(owner)):
    with store.db() as connection:
        row = store.scoped(connection, "runs", run_id, principal)
        view = run_view(connection, row)
    reference = view["artifact"]
    if not reference:
        raise HTTPException(404, "Verified report unavailable")
    try:
        report = model.runtime_client().artifact(reference)
    except ClientError as exc:
        if exc.status not in {404, 409, 410}:
            raise
        raise HTTPException(404, "Verified report unavailable") from exc
    if report != model.oracle(view["dataset"]):
        raise HTTPException(409, "Report failed the synthetic oracle")
    return {"report": report, "reference": reference, "workflow_id": view["workflow_id"], "recomputed": view["recomputed"]}


@app.get("/v1/adaptive/experiences")
def experiences(source: str = Query("synthetic", pattern="^(synthetic|cognitive)$"),
                limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0, le=1000), principal=Depends(owner)):
    with store.db() as connection:
        if source == "cognitive":
            rows = connection.execute("""
                SELECT * FROM adaptive.consented_experiences WHERE owner=%s ORDER BY created_at DESC,experience_id
                LIMIT %s OFFSET %s
            """, (principal, limit, offset)).fetchall()
        else:
            rows = connection.execute("""
                SELECT r.id AS experience_id,r.expires_at,r.dataset,r.kind,r.created_at,r.definition->'plan'->'revision' AS workflow_version,
                       r.definition->'plan'->>'environment' AS environment_fingerprint,t.*
                FROM adaptive.runs r JOIN adaptive.telemetry t ON r.id=t.workflow_id WHERE r.owner=%s AND r.expires_at>now()
                ORDER BY r.created_at DESC,r.id LIMIT %s OFFSET %s
            """, (principal, limit, offset)).fetchall()
    return {"source": source, "experiences": rows, "next_offset": offset + limit if len(rows) == limit else None}


@app.get("/v1/adaptive/performance")
def performance(principal=Depends(owner)):
    cohorts = defaultdict(list)
    classified = Counter()
    with store.db() as connection:
        observations = connection.execute("""
            SELECT t.*, r.definition->'plan'->>'environment' AS environment, r.dataset
            FROM adaptive.telemetry t JOIN adaptive.runs r ON r.id=t.workflow_id
             WHERE r.owner=%s ORDER BY t.finished_at DESC LIMIT 200
        """, (principal,)).fetchall()
    for row in observations:
        phase = "holdout" if row["dataset"].startswith("holdout-") else "observation" if row["dataset"].startswith("observation-") else "live"
        for item in row["tasks"]:
            key = (item["capability_id"], item["service_id"], item["service_version"], item["image_digest"], row["environment"], phase)
            if item["service_id"]:
                cohorts[key].append(item | {"workflow_id": str(row["workflow_id"]), "observed_at": row["finished_at"]})
            if item["status"] in {"FAILED", "TIMED_OUT", "DEAD_LETTERED"}:
                classified[(model.failure_class(item["error_code"]), item["service_id"], item["service_version"])] += 1
    profiles = []
    for key, items in sorted(cohorts.items(), key=lambda pair: str(pair[0])):
        value = model.profile(items)
        fields = ("capability_id", "service_id", "service_version", "image_digest", "environment", "cohort")
        record = dict(zip(fields, key)) | value | {
            "observation_window": [stamp(items[-1]["observed_at"]), stamp(items[0]["observed_at"])],
            "evidence": list(dict.fromkeys(item["workflow_id"] for item in items))[:10],
        }
        check("adaptive-profile", record)
        profiles.append(record)
    return {"profiles": profiles, "failure_patterns": [
        {"type": key[0], "service_id": key[1], "service_version": key[2], "count": count, "recurrent": count >= 2}
        for key, count in sorted(classified.items(), key=str)
    ]}


@app.post("/v1/adaptive/recommendations", status_code=201)
def recommend(principal=Depends(owner)):
    return recommendation_view(store.propose(principal))


def recommendation_view(proposal):
    return {"recommendation_id": proposal["id"], "type": "WORKFLOW_OPTIMIZATION", "status": "PROPOSED",
            "evidence": proposal["evidence"], "uncertainty": "holdout-required", "risk": "synthetic-pure",
            "requires_approval": True, "proposed_change": "Run classification and statistics independently",
            "validation_plan": model.DATASET, "expires_at": proposal["expires_at"], "created_at": proposal["created_at"]}


@app.get("/v1/adaptive/recommendations")
def recommendations(limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0, le=1000), principal=Depends(owner)):
    with store.db() as connection:
        rows = connection.execute("""
            SELECT * FROM adaptive.proposals WHERE owner=%s AND expires_at>now()
            ORDER BY created_at DESC,id LIMIT %s OFFSET %s
        """, (principal, limit, offset)).fetchall()
    return {"recommendations": [recommendation_view(row) for row in rows], "next_offset": offset + limit if len(rows) == limit else None}


@app.get("/v1/adaptive/recommendations/{optimization_id}")
def recommendation(optimization_id: UUID, principal=Depends(owner)):
    with store.db() as connection:
        return recommendation_view(store.scoped(connection, "proposals", optimization_id, principal))


@app.get("/v1/adaptive/optimizations")
def optimizations(limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0, le=1000), principal=Depends(owner)):
    with store.db() as connection:
        rows = connection.execute("""
            SELECT id,fingerprint,evidence,expires_at FROM adaptive.proposals WHERE owner=%s
            ORDER BY created_at DESC,id LIMIT %s OFFSET %s
        """, (principal, limit, offset)).fetchall()
    return {"optimizations": rows, "next_offset": offset + limit if len(rows) == limit else None}


@app.get("/v1/adaptive/optimizations/{optimization_id}")
def optimization(optimization_id: UUID, principal=Depends(owner)):
    with store.db() as connection:
        return store.scoped(connection, "proposals", optimization_id, principal)


@app.post("/v1/adaptive/experiments", status_code=202)
def experiment(document=Depends(read_document), principal=Depends(owner)):
    row = store.create_experiment(principal, document)
    with store.db() as connection:
        return experiment_view(connection, row)


@app.get("/v1/adaptive/experiments/{experiment_id}")
def experiment_status(experiment_id: UUID, principal=Depends(owner)):
    with store.db() as connection:
        return experiment_view(connection, store.scoped(connection, "experiments", experiment_id, principal))


@app.post("/v1/adaptive/experiments/{experiment_id}/cancel", status_code=202)
def cancel(experiment_id: UUID, principal=Depends(owner)):
    with store.db() as connection:
        store.lock(connection, experiment_id)
        row = store.scoped(connection, "experiments", experiment_id, principal)
        if row["state"] not in store.TERMINAL:
            engine.experiment_state(connection, row, "CANCELLED")
            row["state"] = "CANCELLED"
        return experiment_view(connection, row)


def procedure_view(connection, principal):
    active = store.active(connection, principal)
    status = "ACTIVE"
    if active and active["expires_at"] <= now():
        status = "EXPIRED"
    elif active and store.regression(connection, principal, active["proposal_id"], active["activated_at"]):
        status = "SUSPENDED"
    return {"procedure_id": str(uuid5(UUID("24c6696a-822b-4608-a1e4-a08d17005fc6"), principal)),
            "active_revision": 2 if active and status != "EXPIRED" else 1, "environment": model.ENVIRONMENT,
            "status": status, "proposal_id": active["proposal_id"] if active else None}


@app.get("/v1/adaptive/procedures")
def procedures(principal=Depends(owner)):
    with store.db() as connection:
        return {"procedures": [procedure_view(connection, principal)]}


@app.get("/v1/adaptive/procedures/{procedure_id}/versions")
def versions(procedure_id: UUID, principal=Depends(owner)):
    with store.db() as connection:
        current = procedure_view(connection, principal)
        if current["procedure_id"] != str(procedure_id):
            raise HTTPException(404, "Procedure unavailable")
        changes = connection.execute("""
            SELECT action,proposal_id,evidence_digest,created_at FROM adaptive.decisions WHERE owner=%s ORDER BY id
        """, (principal,)).fetchall()
    return current | {"versions": [model.blueprint(1), model.blueprint(2)] if changes else [model.blueprint(1)], "history": changes}


@app.get("/v1/adaptive/promotions")
def promotions(after: int = Query(0, ge=0, lt=2**63), limit: int = Query(20, ge=1, le=50), principal=Depends(owner)):
    with store.db() as connection:
        rows = connection.execute("""
            SELECT * FROM adaptive.decisions WHERE owner=%s AND id>%s ORDER BY id LIMIT %s
        """, (principal, after, limit)).fetchall()
    return {"decisions": rows, "next_after": rows[-1]["id"] if rows else after}


@app.get("/v1/adaptive/events")
def events(after: int = Query(0, ge=0, lt=2**63), limit: int = Query(20, ge=1, le=50),
           stream: bool = False, principal=Depends(owner)):
    def read(cursor):
        with store.db() as connection:
            return connection.execute("""
                SELECT sequence,event,subject_id::text,message_id::text,created_at::text FROM adaptive.audit
                WHERE owner=%s AND sequence>%s ORDER BY sequence LIMIT %s
            """, (principal, cursor, limit)).fetchall()

    if stream:
        async def frames():
            cursor = after
            deadline = monotonic() + 8
            while monotonic() < deadline:
                for record in await asyncio.to_thread(read, cursor):
                    cursor = record["sequence"]
                    yield f"id: {cursor}\nevent: {record['event']}\ndata: {json.dumps(record)}\n\n"
                await asyncio.sleep(0.6)
        return StreamingResponse(frames(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})
    rows = read(after)
    return {"events": rows, "next_after": rows[-1]["sequence"] if rows else after}
