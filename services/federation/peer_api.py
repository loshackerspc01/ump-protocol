"""Inbound federation operations, reachable only over the verified edge socket."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from urllib.parse import unquote
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from psycopg.types.json import Jsonb

from services.common import api, read_document
from services.contracts import check
from services.distributed.wire import now, stamp
from ump.ai import ClientError
from . import model


@asynccontextmanager
async def lifespan(app):
    with model.db() as db:
        model.init(db)
    from .runner import run

    task = asyncio.create_task(run())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


app = api("UMP Federation peer", lifespan=lifespan)
BASE = "/federation/v1"


@app.exception_handler(ClientError)
async def unavailable(request: Request, exc: ClientError):
    return JSONResponse({"detail": "Local authority could not complete the operation"},
                        status_code=503 if exc.status in (429, 500, 502, 503, 504) else exc.status)


def authorize(x_ump_peer_cert: str = Header(default=""), x_ump_peer_verify: str = Header(default="")):
    model.own()
    if x_ump_peer_verify != "SUCCESS" or not 1 <= len(x_ump_peer_cert) <= 8192:
        raise HTTPException(403, "Verified client certificate required")
    try:
        fingerprint = model.certificate_hash(unquote(x_ump_peer_cert))
    except ValueError as exc:
        raise HTTPException(403, "Invalid client certificate") from exc
    with model.db() as db:
        row = db.execute("SELECT id FROM federation.peers WHERE fingerprint=%s", (fingerprint,)).fetchone()
        if row is None:
            raise HTTPException(403, "Client certificate is outside the explicit allowlist")
        record = model.peer(db, row["id"])
        return record["id"], fingerprint


def authorized(db, principal, *, lock=False, verified=True):
    peer_id, fingerprint = principal
    if lock:
        db.execute("SELECT id FROM federation.peers WHERE id=%s FOR UPDATE", (peer_id,))
    peer = model.peer(db, peer_id)
    if peer["fingerprint"] != fingerprint:
        raise HTTPException(403, "Peer identity changed")
    if verified and (not peer["handshake_until"] or peer["handshake_until"] <= now()):
        raise HTTPException(409, "Fresh federation handshake required")
    return peer


@app.post(BASE + "/hello")
def hello(doc=Depends(read_document), principal=Depends(authorize)):
    check("federation-hello", doc)
    local = model.own()
    expires = datetime.fromisoformat(doc["expiration"])
    with model.db() as db:
        peer = authorized(db, principal, lock=True, verified=False)
        identity = doc["identity"]
        if (doc["origin_instance_id"] != peer["id"] or doc["target_instance_id"] != local["instance_id"]
            or identity["instance_id"] != peer["id"] or identity["public_identity"] != peer["fingerprint"]
            or identity["trust_domain"] != peer["trust_domain"] or identity["region"] != peer["region"]
            or datetime.fromisoformat(identity["identity_expiration"]) <= now()
            or model.VERSION not in identity["protocol_versions"]
            or not now() < expires <= now() + timedelta(seconds=30)):
            raise HTTPException(403, "Peer handshake binding denied")
        inserted = db.execute("""
            INSERT INTO federation.nonces(peer_id,id,valid_until) VALUES (%s,%s,%s)
            ON CONFLICT DO NOTHING RETURNING id
        """, (peer["id"], doc["message_id"], expires)).fetchone()
        if not inserted:
            raise HTTPException(409, "Handshake nonce was already used")
        db.execute("UPDATE federation.peers SET handshake_until=now()+interval '30 seconds' WHERE id=%s", (peer["id"],))
    return {"challenge": doc["message_id"], "identity": local}


@app.get(BASE + "/catalog")
def catalog(principal=Depends(authorize)):
    local = model.own()
    with model.db() as db:
        peer = authorized(db, principal)
    expiry = min(datetime.fromisoformat(local["identity_expiration"]), now() + timedelta(seconds=20))
    entries = []
    for kind in sorted(peer["exports"]):
        binding = model.RUNTIME[kind]
        resolved = model.runtime().capability(binding["capability"], service=binding["service_id"],
                                              version=binding["service_version"])
        if resolved == binding:
            entries.append(model.record_capability(local["instance_id"], local["region"], kind, expiry))
    return {"entries": entries}


def status_body(row, state):
    doc = row["document"]
    status = {"protocol_version": model.VERSION, "origin_instance_id": row["peer_id"],
              "target_instance_id": model.own()["instance_id"], "execution_id": str(row["id"]),
              "remote_workflow_id": str(row["runtime_id"]), "correlation_id": str(row["correlation_id"]),
              "status": state, "updated_at": stamp(now())}
    if doc:
        assert status["origin_instance_id"] == doc["origin_instance_id"]
    check("federation-status", status)
    return status


@app.post(BASE + "/executions", status_code=202)
def accept(doc=Depends(read_document), principal=Depends(authorize)):
    check("federation-execution", doc)
    local = model.own()["instance_id"]
    with model.db() as db:
        peer = authorized(db, principal, lock=True)
        allowed = {model.global_id(local, kind): kind for kind in peer["exports"]}
        kind = allowed.get(doc["capability_reference"])
        expiry = datetime.fromisoformat(doc["expiration"])
        if (not kind or doc["origin_instance_id"] != peer["id"] or doc["target_instance_id"] != local
            or doc["classification"] != model.CLASSIFICATION or doc["delegation_depth"] != 1
            or doc["service_version"] != model.RUNTIME[kind]["service_version"]
            or doc["message_id"] != doc["idempotency_key"] or not now() < expiry <= now() + timedelta(seconds=60)):
            raise HTTPException(403, "Execution scope, expiry or delegation denied")
        model.verify_artifact(doc["artifact"], peer["id"], local, doc["workflow_id"], model.RUNTIME[kind]["input_schema"])
        identity, _ = model.remote_workflow(peer["id"], doc, kind)
        fingerprint = model.digest(doc)
        previous = db.execute("SELECT * FROM federation.incoming WHERE peer_id=%s AND id=%s",
                              (peer["id"], doc["message_id"])).fetchone()
        if previous:
            if previous["fingerprint"] != fingerprint:
                raise HTTPException(409, "Idempotency key has a conflicting binding")
            return status_body(previous, "CANCELLED" if previous["cancelled"] else
                               "RUNNING" if previous["submitted"] else "QUEUED")
        count = db.execute("""
            SELECT count(*) AS total FROM federation.incoming
            WHERE peer_id=%s AND created_at>now()-interval '1 minute'
        """, (peer["id"],)).fetchone()["total"]
        if count >= model.config()["peer_limit"]:
            raise HTTPException(429, "Peer execution budget exhausted")
        row = db.execute("""
            INSERT INTO federation.incoming(peer_id,id,runtime_id,fingerprint,document,correlation_id,access_until,deadline_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *
        """, (peer["id"], doc["message_id"], identity, fingerprint, Jsonb(doc), doc["correlation_id"],
              expiry, min(expiry, now() + timedelta(seconds=doc["budget_seconds"])))).fetchone()
        model.audit(db, "transfer.verified", peer_id=peer["id"], run=identity, correlation=row["correlation_id"])
    return status_body(row, "QUEUED")


def get_job(db, execution, principal, *, lock=False):
    peer = authorized(db, principal, lock=lock)
    row = db.execute("SELECT * FROM federation.incoming WHERE peer_id=%s AND id=%s AND access_until>now()"
                     + (" FOR UPDATE" if lock else ""), (peer["id"], execution)).fetchone()
    if not row:
        raise HTTPException(404, "Execution is outside peer scope or expired")
    return row


@app.get(BASE + "/executions/{execution}")
def status(execution: UUID, principal=Depends(authorize)):
    with model.db() as db:
        row = get_job(db, execution, principal)
    state = "CANCELLED" if row["cancelled"] else "QUEUED"
    if row["submitted"] and not row["cancelled"]:
        state = model.runtime().status(str(row["runtime_id"]))["status"]
        if state in model.TERMINAL:
            with model.db() as db:
                authorized(db, principal)
                model.audit(db, f"execution.{state.lower()}", peer_id=row["peer_id"], run=row["runtime_id"],
                            correlation=row["correlation_id"])
    return status_body(row, state)


@app.get(BASE + "/executions/{execution}/result")
def result(execution: UUID, principal=Depends(authorize)):
    with model.db() as db:
        row = get_job(db, execution, principal)
        if row["cancelled"] or not row["submitted"]:
            raise HTTPException(409, "Execution result is unavailable")
        status = model.runtime().status(str(row["runtime_id"]))
        if status["status"] != "COMPLETED":
            raise HTTPException(409, "Execution must complete before transfer")
        ref = status["tasks"]["execute"]["artifact"]
        check("artifact-reference", ref)
        data = model.runtime().artifact(ref)
        doc = model.artifact(data, model.own()["instance_id"], row["peer_id"], row["document"]["workflow_id"],
                             ref["artifact_id"], ref["output_schema"])
        check("federation-artifact", doc)
        return doc


@app.post(BASE + "/executions/{execution}/cancel")
def cancel(execution: UUID, principal=Depends(authorize)):
    with model.db() as db:
        row = get_job(db, execution, principal, lock=True)
        if row["submitted"]:
            model.runtime().cancel(str(row["runtime_id"]))
        db.execute("UPDATE federation.incoming SET cancelled=true, document=document #- '{artifact,data}' WHERE peer_id=%s AND id=%s",
                   (row["peer_id"], execution))
        model.audit(db, "execution.cancelled", peer_id=row["peer_id"], run=row["runtime_id"],
                    correlation=row["correlation_id"])
    return status_body(row, "CANCELLED")


@app.get(BASE + "/executions/{execution}/events/{after}")
def bridge(execution: UUID, after: int, principal=Depends(authorize)):
    if not 0 <= after < 2**63:
        raise HTTPException(422, "Invalid federation event checkpoint")
    with model.db() as db:
        row = get_job(db, execution, principal)
        records = db.execute("""
            SELECT sequence,message_id,kind,at FROM federation.events
            WHERE run_id=%s AND peer_id=%s AND sequence>%s AND kind=ANY(%s)
            ORDER BY sequence LIMIT 16
        """, (row["runtime_id"], row["peer_id"], after, sorted(model.EVENT_BRIDGE))).fetchall()
    local = model.own()["instance_id"]
    events = [{"sequence": record["sequence"], "event": {"message_id": str(record["message_id"]),
              "instance_id": local, "peer_id": row["peer_id"], "correlation_id": str(row["correlation_id"]),
              "event": record["kind"], "timestamp": stamp(record["at"])}} for record in records]
    return {"items": events}
