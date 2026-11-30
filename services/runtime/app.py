"""Synchronous execution of the fixed reference binding, with durable results."""

from datetime import datetime, timezone
from hashlib import sha256
import logging
import os
from uuid import uuid4

from fastapi import Depends, HTTPException
from fastapi.responses import Response
from psycopg.types.json import Jsonb

from services.builtin import NORMALIZER
from services.common import api, connect, json_bytes, read_document
from services.contracts import check
from ump.text import normalize
from .registry import registry_ready, resolve

app = api("UMP Runtime")
ROLE = "ump_runtime"
log = logging.getLogger(__name__)


@app.get("/healthz")
def health():
    with connect(ROLE) as db:
        db.execute("SELECT 1 FROM runtime.executions LIMIT 1")
    registry_ready()
    return {"status": "ok"}


def replay(row: dict, request_bytes: bytes) -> dict:
    if row["request_body"] != request_bytes:
        raise HTTPException(409, "message_id already belongs to another request")
    return row["response"]


def terminal_messages(request: dict, manifest: dict, execution_id: str):
    response = {
        key: request[key] for key in
        ("protocol_version", "schema_version", "correlation_id", "workflow_id", "task_id", "trace_context")
        if key in request
    }
    response.update(
        message_type="execution.response",
        message_id=str(uuid4()),
        causation_id=request["message_id"],
        execution_id=execution_id,
        source_service="runtime",
        target_service=manifest["service_id"],
        service_version=manifest["service_version"],
    )
    artifact = None
    artifact_id = None
    try:
        result = normalize(request["payload"])
        check("normalize-output", result)
        artifact = json_bytes(result)
    except Exception:
        log.exception("Static normalizer failed for execution %s", execution_id)
        response.update(
            status="failed",
            error={"code": "execution_failed", "message": "Static service result unavailable", "retryable": False},
        )
    else:
        artifact_id = str(uuid4())
        response.update(status="succeeded", artifact_references=[{
            "artifact_id": artifact_id,
            "content_type": "application/json",
            "schema": manifest["output_schema"],
            "sha256": sha256(artifact).hexdigest(),
            "owner": manifest["service_id"],
            "permissions": ["runtime-client:read"],
            "retention": "development-manual",
        }])
    response["timestamp"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    event = {
        **response,
        "message_type": "execution.completed" if artifact is not None else "execution.failed",
        "message_id": str(uuid4()),
        "event_id": str(uuid4()),
    }
    check("execution-response", response)
    check("event", event)
    return response, event, artifact_id, artifact


@app.post("/executions")
def execute(request: dict = Depends(read_document)):
    check("execution-request", request)
    request_id = request["message_id"]
    request_bytes = json_bytes(request)
    lookup = "SELECT request_body, response FROM runtime.executions WHERE request_id = %s"
    with connect(ROLE) as db:
        previous = db.execute(lookup, (request_id,)).fetchone()
        if previous is not None:
            return replay(previous, request_bytes)

    manifest = resolve(request["capability"], request.get("target_service"), request.get("service_version"))
    if manifest != NORMALIZER:
        raise HTTPException(422, "Capability has no trusted executable binding in this Runtime")
    check("normalize-input", request["payload"])

    execution_id = str(uuid4())
    with connect(ROLE) as db:
        claim = db.execute(
            """
            INSERT INTO runtime.executions (request_id, execution_id, request_body, status)
            VALUES (%s, %s, %s, 'running')
            ON CONFLICT (request_id) DO NOTHING
            RETURNING execution_id
            """,
            (request_id, execution_id, request_bytes),
        ).fetchone()
        if claim is None:
            return replay(db.execute(lookup, (request_id,)).fetchone(), request_bytes)

        response, event, artifact_id, artifact = terminal_messages(request, manifest, execution_id)
        db.execute(
            """
            UPDATE runtime.executions
            SET status = %s, response = %s, event = %s, artifact_id = %s, artifact = %s
            WHERE request_id = %s
            """,
            (response["status"], Jsonb(response), Jsonb(event), artifact_id, artifact, request_id),
        )
    return response


@app.get("/executions/{execution_id}")
def execution(execution_id: str):
    check("uuid", execution_id)
    with connect(ROLE) as db:
        row = db.execute(
            "SELECT response FROM runtime.executions WHERE execution_id = %s", (execution_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Execution unavailable")
    return row["response"]


@app.get("/artifacts/{artifact_id}")
def get_artifact(artifact_id: str):
    check("uuid", artifact_id)
    with connect(ROLE) as db:
        row = db.execute("SELECT artifact FROM runtime.executions WHERE artifact_id = %s", (artifact_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Artifact unavailable")
    return Response(content=row["artifact"], media_type="application/json")


# Offer the independent distributed profile on the same internal HTTP service.
if os.environ.get("UMP_DISTRIBUTED") == "1":
    from services.distributed.api import router

    app.include_router(router)
