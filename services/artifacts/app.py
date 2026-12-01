"""Workflow-scoped metadata and integrity-checked S3 objects."""

import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
from functools import lru_cache
import logging

from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from botocore.session import get_session
from fastapi import Depends, Header, HTTPException, Request
from fastapi.responses import Response
import psycopg
from psycopg.types.json import Jsonb

from services.common import api, connect, json_bytes, secret
from services.contracts import check, check_contract
from services.distributed.auth import authenticate, principals
from services.distributed.wire import MAX_ARTIFACT_BYTES, decode, digest, enqueue, envelope, now, stamp

ROLE = "ump_artifact"
BUCKET = "ump-artifacts"
log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def storage():
    return get_session().create_client(
        "s3", endpoint_url="http://object-storage:3900", region_name="garage",
        aws_access_key_id=secret("object/access"), aws_secret_access_key=secret("object/secret"),
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"},
                      retries={"total_max_attempts": 1}, connect_timeout=1, read_timeout=2,
                      request_checksum_calculation="when_required", response_checksum_validation="when_required"),
    )


def actor(authorization: str = Header(default="")) -> str:
    return authenticate(authorization, principals())


async def read_artifact(request: Request):
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Expected application/json")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_ARTIFACT_BYTES:
            raise HTTPException(413, "Artifact exceeds byte limit")
        body.extend(chunk)
    try:
        return decode(bytes(body), maximum=MAX_ARTIFACT_BYTES)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(400, "Invalid JSON artifact") from exc


def get_grant(db, execution_id, principal, *, lock=False):
    check("uuid", execution_id)
    if lock:
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 721078023))", (execution_id,))
    grant = db.execute("SELECT * FROM artifact.grants WHERE execution_id = %s", (execution_id,)).fetchone()
    if not grant or grant["worker"] != principal or not grant["active"] or grant["expires_at"] <= now():
        raise HTTPException(403, "No active execution grant")
    return grant


def artifact_event(db, grant, ref, state):
    name = f"artifact.{state}"
    document = envelope(name, "artifact-store", grant["correlation_id"], trace=grant["trace_context"], cause=grant["command_id"],
                        workflow_id=ref["workflow_id"], task_id=ref["task_id"], execution_id=ref["execution_id"],
                        artifact_references=[ref])
    enqueue(db, f"ump.event.{name}", "artifact-event", document)


def cleanup_one():
    with connect(ROLE) as db:
        row = db.execute("""
            SELECT o.* FROM artifact.objects o JOIN artifact.grants g ON g.execution_id = o.id
            WHERE o.state = 'DELETING'
               OR (o.state = 'READY' AND o.expires_at <= now())
               OR (o.state = 'PENDING' AND (g.expires_at <= now() OR NOT g.active))
            ORDER BY o.reserved_at LIMIT 1 FOR UPDATE OF o SKIP LOCKED
        """).fetchone()
        if row is None:
            return False
        storage().delete_object(Bucket=BUCKET, Key=str(row["id"]))
        db.execute("UPDATE artifact.objects SET state = 'DELETED' WHERE id = %s", (row["id"],))
        grant = db.execute("SELECT * FROM artifact.grants WHERE execution_id = %s", (row["id"],)).fetchone()
        artifact_event(db, grant, row["reference"], "expired" if row["state"] == "READY" else "deleted")
    return True


async def janitor():
    while True:
        try:
            processed = await asyncio.to_thread(cleanup_one)
        except (psycopg.OperationalError, BotoCoreError, ClientError):
            processed = False
            log.warning("Artifact maintenance will retry")
        if not processed:
            await asyncio.sleep(0.5)


@asynccontextmanager
async def lifespan(app):
    maintenance = asyncio.create_task(janitor())
    try:
        yield
    finally:
        maintenance.cancel()
        await asyncio.gather(maintenance, return_exceptions=True)


app = api("UMP Artifact Store", lifespan=lifespan)


@app.exception_handler(BotoCoreError)
@app.exception_handler(ClientError)
async def storage_error(request, exc):
    from fastapi.responses import JSONResponse

    return JSONResponse({"detail": "Object storage unavailable"}, status_code=503)


@app.get("/healthz")
def health():
    with connect(ROLE) as db:
        db.execute("SELECT 1 FROM artifact.objects LIMIT 1")
    storage().head_bucket(Bucket=BUCKET)
    return {"status": "ok"}


@app.get("/grants/{execution_id}")
def authorize_attempt(execution_id: str, principal: str = Depends(actor)):
    with connect(ROLE) as db:
        grant = get_grant(db, execution_id, principal)
        row = db.execute("SELECT reference FROM artifact.objects WHERE id = %s AND state = 'READY'", (execution_id,)).fetchone()
    return {
        "workflow_id": str(grant["workflow_id"]), "task_id": grant["task_id"],
        "message_id": str(grant["command_id"]), "correlation_id": str(grant["correlation_id"]),
        "trace_context": grant["trace_context"], "artifact_references": grant["inputs"],
        "artifact": row["reference"] if row else None,
    }


@app.post("/objects/{execution_id}")
def create(execution_id: str, value=Depends(read_artifact), principal: str = Depends(actor)):
    data = json_bytes(value)
    if len(data) > MAX_ARTIFACT_BYTES:
        raise HTTPException(413, "Canonical artifact exceeds byte limit")
    checksum = digest(data)
    with connect(ROLE) as db:
        grant = get_grant(db, execution_id, principal, lock=True)
        check_contract(grant["output_schema"], value)
        created = now()
        expires = created + timedelta(days=1)
        ref = {
            "artifact_id": execution_id, "execution_id": execution_id, "workflow_id": str(grant["workflow_id"]),
            "task_id": grant["task_id"], "source_service": principal, "schema_version": "1",
            "output_schema": grant["output_schema"], "checksum_sha256": checksum, "size_bytes": len(data),
            "created_at": stamp(created), "expires_at": stamp(expires), "content_type": "application/json",
            "storage_reference": f"urn:ump:artifact:{execution_id}", "ownership": grant["owner"],
            "access_policy": "workflow-and-explicit-task-grants",
        }
        check("artifact-reference", ref)
        db.execute("""
            INSERT INTO artifact.objects (id, reference, expires_at, state)
            VALUES (%s, %s, %s, 'PENDING') ON CONFLICT DO NOTHING
        """, (execution_id, Jsonb(ref), expires))
    # A reservation survives an interruption after PUT and allows deterministic recovery/cleanup.
    with connect(ROLE) as db:
        grant = get_grant(db, execution_id, principal, lock=True)
        row = db.execute("SELECT * FROM artifact.objects WHERE id = %s FOR UPDATE", (execution_id,)).fetchone()
        ref = row["reference"]
        if ref["checksum_sha256"] != checksum or row["state"] not in {"PENDING", "READY"}:
            raise HTTPException(409, "Artifact conflicts with its reservation")
        if row["state"] == "PENDING":
            storage().put_object(Bucket=BUCKET, Key=execution_id, Body=data, ContentType="application/json")
            db.execute("UPDATE artifact.objects SET state = 'READY' WHERE id = %s", (execution_id,))
            artifact_event(db, grant, ref, "created")
    return ref


def lookup(db, artifact_id, principal, attempt):
    check("uuid", artifact_id)
    row = db.execute("""
        SELECT * FROM artifact.objects WHERE id = %s AND state = 'READY' AND expires_at > now()
    """, (artifact_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Artifact unavailable")
    ref = row["reference"]
    if (principal == "runtime" or principal == ref["ownership"]
            or (principal == "adaptive-evidence" and ref["ownership"] == "adaptive-experiment")):
        return ref
    if attempt:
        grant = get_grant(db, attempt, principal)
        if ref in grant["inputs"].values():
            return ref
    raise HTTPException(404, "Artifact unavailable")


@app.get("/objects/{artifact_id}")
def metadata(artifact_id: str, principal: str = Depends(actor), x_ump_execution: str | None = Header(default=None)):
    with connect(ROLE) as db:
        return lookup(db, artifact_id, principal, x_ump_execution)


@app.get("/objects/{artifact_id}/data")
def read(artifact_id: str, principal: str = Depends(actor), x_ump_execution: str | None = Header(default=None)):
    with connect(ROLE) as db:
        ref = lookup(db, artifact_id, principal, x_ump_execution)
    try:
        response = storage().get_object(Bucket=BUCKET, Key=artifact_id)
    except ClientError as exc:
        if exc.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
            raise HTTPException(409, "Artifact bytes missing") from exc
        raise
    with response["Body"] as body:
        data = body.read(MAX_ARTIFACT_BYTES + 1)
    if len(data) != ref["size_bytes"] or digest(data) != ref["checksum_sha256"]:
        raise HTTPException(409, "Artifact checksum mismatch")
    return Response(content=data, media_type="application/json", headers={"Cache-Control": "no-store"})


@app.delete("/objects/{artifact_id}", status_code=202)
def delete(artifact_id: str, principal: str = Depends(actor)):
    check("uuid", artifact_id)
    with connect(ROLE) as db:
        row = db.execute("SELECT * FROM artifact.objects WHERE id = %s FOR UPDATE", (artifact_id,)).fetchone()
        if row is None or row["reference"]["ownership"] != principal:
            raise HTTPException(404, "Artifact unavailable")
        status = db.execute("SELECT status FROM distributed.workflows WHERE id = %s",
                            (row["reference"]["workflow_id"],)).fetchone()["status"]
        if status == "RUNNING":
            raise HTTPException(409, "Active workflow retains this artifact")
        if row["state"] != "DELETED":
            db.execute("UPDATE artifact.objects SET state = 'DELETING' WHERE id = %s", (artifact_id,))
    return {"artifact_id": artifact_id}
