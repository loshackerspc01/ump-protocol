"""Local-only APIs for the approved proxy workers, Studio, and operator."""

from contextlib import asynccontextmanager
from datetime import timedelta
import json
from uuid import UUID, uuid5

from fastapi import Depends, Header, HTTPException, Query
from psycopg.types.json import Jsonb

from services.common import api, read_document, secret
from services.contracts import ContractError, check
from services.distributed.auth import authenticate
from services.distributed.wire import now, stamp
from . import model


@asynccontextmanager
async def lifespan(app):
    with model.db() as db:
        model.init(db)
    yield


app = api("UMP Federation local API", lifespan=lifespan)
BASE = "/federation/local"


def worker(authorization: str = Header(default="")):
    return authenticate(authorization, json.loads(secret("database/proxies.json")))


def reader(authorization: str = Header(default="")):
    return authenticate(authorization, {"federation-read": secret("read/token")})


def operator(authorization: str = Header(default="")):
    return authenticate(authorization, {"federation-admin": secret("admin/token")})


@app.get("/healthz")
def health():
    with model.db() as db:
        db.execute("SELECT 1 FROM federation.peers LIMIT 1")
    return {"status": "ok"}


@app.post(BASE + "/dispatch", status_code=202)
def dispatch(document=Depends(read_document), principal=Depends(worker)):
    if set(document) != {"execution_id", "data"}:
        raise ContractError("Invalid local dispatch fields")
    check("uuid", document["execution_id"])
    local = model.own()["instance_id"]
    config = model.config()
    kind = principal.removeprefix("fed-proxy-")
    with model.db() as db:
        grant = db.execute("""SELECT * FROM federation.local_grants WHERE execution_id=%s AND worker=%s
                              AND active AND expires_at>now()""", (document["execution_id"], principal)).fetchone()
        if (not grant or grant["owner"] not in config["local_owners"]
            or grant["classification"] != model.CLASSIFICATION):
            raise HTTPException(403, "Active classified task grant required")
        ref = grant["inputs"].get("source")
        if not ref:
            raise HTTPException(403, "Granted source is required")
        check("artifact-reference", ref)
        identity = uuid5(model.NAMESPACE, f"{local}:{grant['workflow_id']}:{grant['task_id']}")
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,721078090))", (str(identity),))
        previous = db.execute("SELECT peer_id,fingerprint FROM federation.outgoing WHERE id=%s", (identity,)).fetchone()
        peer_id = previous["peer_id"] if previous else config["routes"].get(kind)
        peer = model.peer(db, peer_id)
        if kind not in peer["imports"]:
            raise HTTPException(403, "Capability has no permitted route")
        source = model.artifact(document["data"], local, peer_id, grant["workflow_id"],
                                ref["artifact_id"], ref["output_schema"])
        if source["checksum_sha256"] != ref["checksum_sha256"] or source["size_bytes"] != ref["size_bytes"]:
            raise HTTPException(403, "Payload differs from the granted source artifact")
        binding = model.RUNTIME[kind]
        model.verify_artifact(source, local, peer_id, grant["workflow_id"], binding["input_schema"])
        fingerprint = model.digest(source)
        if previous:
            if previous["fingerprint"] != fingerprint:
                raise HTTPException(409, "Immutable federation job input changed")
            return {"execution_id": str(identity)}
        expires = min(grant["expires_at"], now() + timedelta(seconds=47))
        budget = min(15, max(1, int((expires - now()).total_seconds())))
        doc = {"protocol_version": model.VERSION, "message_id": str(identity), "idempotency_key": str(identity),
               "origin_instance_id": local, "target_instance_id": peer_id, "workflow_id": str(grant["workflow_id"]),
               "task_id": grant["task_id"], "correlation_id": str(grant["correlation_id"]),
               "capability_reference": model.global_id(peer_id, kind), "service_version": binding["service_version"],
               "expiration": stamp(expires), "budget_seconds": budget, "delegation_depth": 1, "operation": "execute",
               "classification": model.CLASSIFICATION, "artifact": source}
        if grant["trace_context"]:
            doc["trace_context"] = grant["trace_context"]
        check("federation-execution", doc)
        db.execute("""
            INSERT INTO federation.outgoing(id,peer_id,workflow_id,task_id,worker,correlation_id,fingerprint,document,valid_until)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (identity, peer_id, grant["workflow_id"], grant["task_id"], principal, grant["correlation_id"],
              fingerprint, Jsonb(doc), expires))
        model.audit(db, "execution.queued", peer_id=peer_id, run=identity, correlation=grant["correlation_id"])
    return {"execution_id": str(identity)}


@app.get(BASE + "/jobs/{execution}")
def job(execution: UUID, grant: UUID, principal=Depends(worker)):
    with model.db() as db:
        row = db.execute("""
            SELECT j.state,j.result,j.error,p.state AS peer_state FROM federation.outgoing j
            JOIN federation.local_grants g ON g.workflow_id=j.workflow_id AND g.task_id=j.task_id AND g.worker=j.worker
            JOIN federation.peers p ON p.id=j.peer_id
            WHERE j.id=%s AND j.worker=%s AND g.execution_id=%s AND g.active AND g.expires_at>now()
              AND j.valid_until>now()
        """, (execution, principal, grant)).fetchone()
    if not row:
        raise HTTPException(404, "Execution outside worker grant")
    if row.pop("peer_state") == "REVOKED":
        raise HTTPException(403, "Peer trust revoked")
    return row


@app.get(BASE + "/snapshot")
def snapshot(principal=Depends(reader)):
    local = model.own()
    config = model.config()
    with model.db() as db:
        peers = db.execute("SELECT id,state,last_seen,latency_ms,failures FROM federation.peers ORDER BY id").fetchall()
        peers = [row | {"region": config["peers"][row["id"]]["region"],
                        "trust_domain": config["peers"][row["id"]]["trust_domain"]} for row in peers if row["id"] in config["peers"]]
        catalog = db.execute("""
            SELECT c.document FROM federation.catalog c JOIN federation.peers p ON p.id=c.peer_id
            WHERE c.expires_at>now() AND p.state='CONNECTED' ORDER BY c.reference
        """).fetchall()
        counts = db.execute("""
            SELECT p.id,count(j.id) FILTER (WHERE j.state IN ('QUEUED','RUNNING')) AS active
            FROM federation.peers p LEFT JOIN federation.outgoing j ON j.peer_id=p.id GROUP BY p.id ORDER BY p.id
        """).fetchall()
        events = db.execute("""
            SELECT sequence,message_id,peer_id,kind,at FROM federation.events
            WHERE run_id IS NULL ORDER BY sequence DESC LIMIT 30
        """).fetchall()
    return {"instance": {k: local[k] for k in ("instance_id", "instance_name", "trust_domain", "region")},
            "peers": peers, "catalog": [row["document"] for row in catalog],
            "routes": config["routes"], "events": events, "counts": counts}


@app.get(BASE + "/executions/{workflow}")
def executions(workflow: UUID, owner: str, principal=Depends(reader)):
    check("identifier", owner)
    with model.db() as db:
        if not db.execute("SELECT 1 FROM federation.local_workflows WHERE id=%s AND owner=%s", (workflow, owner)).fetchone():
            raise HTTPException(404, "Workflow is outside owner scope")
        rows = db.execute("""
            SELECT id,peer_id,workflow_id,task_id,correlation_id,state,tries,reconciled,remote_workflow_id,
                   result_reference,error,created_at,updated_at,
                   (SELECT count(*) FROM federation.remote_events e WHERE e.execution_id=j.id) AS remote_events,
                   document->>'capability_reference' AS capability_reference,
                   (document->'artifact') - 'data' AS source_reference
            FROM federation.outgoing j WHERE workflow_id=%s ORDER BY task_id
        """, (workflow,)).fetchall()
    return {"items": rows}


@app.post(BASE + "/peers/{peer_id}/revoke")
def revoke(peer_id: str, principal=Depends(operator)):
    with model.db() as db:
        model.peer(db, peer_id, available=False)
        revoked = db.execute("""
            UPDATE federation.peers SET state='REVOKED',handshake_until=NULL,updated_at=now()
            WHERE id=%s AND state!='REVOKED' RETURNING id
        """, (peer_id,)).fetchone()
        db.execute("DELETE FROM federation.catalog WHERE peer_id=%s", (peer_id,))
        if revoked:
            model.audit(db, "peer.revoked", peer_id=peer_id)
    return {"state": "REVOKED"}


@app.post(BASE + "/peers/{peer_id}/rotate")
def rotate(peer_id: str, document=Depends(read_document), principal=Depends(operator)):
    if set(document) != {"fingerprint"} or not model.valid_fingerprint(document["fingerprint"]):
        raise ContractError("Invalid certificate fingerprint")
    with model.db() as db:
        db.execute("SELECT id FROM federation.peers WHERE id=%s FOR UPDATE", (peer_id,))
        current = model.peer(db, peer_id)
        if db.execute("SELECT 1 FROM federation.peers WHERE fingerprint=%s AND id<>%s",
                      (document["fingerprint"], peer_id)).fetchone():
            raise HTTPException(409, "Peer certificate is already assigned")
        if document["fingerprint"] != current["fingerprint"]:
            db.execute("""
                UPDATE federation.peers SET fingerprint=%s,state='TRUSTED',handshake_until=NULL,updated_at=now()
                WHERE id=%s
            """, (document["fingerprint"], peer_id))
            db.execute("DELETE FROM federation.catalog WHERE peer_id=%s", (peer_id,))
            model.audit(db, "identity.rotated", peer_id=peer_id)
    return {"state": "TRUSTED"}


@app.get(BASE + "/events")
def events(after: int = Query(0, ge=0, lt=2**63), principal=Depends(reader)):
    direction = "ASC" if after else "DESC"
    with model.db() as db:
        rows = db.execute(f"""
            SELECT sequence,message_id,peer_id,kind,at FROM federation.events
            WHERE run_id IS NULL AND sequence>%s ORDER BY sequence {direction} LIMIT 50
        """, (after,)).fetchall()
    return {"items": rows if after else list(reversed(rows))}
