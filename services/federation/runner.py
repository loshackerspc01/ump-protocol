"""Reconcile durable federation work and observe directly authorized peers."""

import asyncio
from datetime import datetime, timedelta
import logging
from time import monotonic
from uuid import uuid4, uuid5

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from services.contracts import ContractError, check
from services.distributed.wire import now, stamp
from ump.ai import ClientError
from . import model, telemetry

log = logging.getLogger(__name__)


def handshake(peer, target):
    local = model.own()
    nonce = str(uuid4())
    response = target.call("/hello", method="POST", body={
        "protocol_version": model.VERSION, "origin_instance_id": local["instance_id"],
        "target_instance_id": peer["id"], "message_id": nonce,
        "expiration": stamp(now() + timedelta(seconds=20)), "identity": local,
    })
    identity = response["identity"]
    check("federation-identity", identity)
    if (response["challenge"] != nonce or identity["instance_id"] != peer["id"]
        or identity["public_identity"] != peer["fingerprint"] or identity["trust_domain"] != peer["trust_domain"]
        or identity["region"] != peer["region"] or datetime.fromisoformat(identity["identity_expiration"]) <= now()):
        raise ContractError("Unexpected federation handshake identity")


def refresh(peer_id):
    start = monotonic()
    with model.db() as db:
        peer = model.peer(db, peer_id, available=False)
        if peer["state"] == "REVOKED":
            return
        if datetime.fromisoformat(peer["expiration"]) <= now():
            db.execute("UPDATE federation.peers SET state='DEGRADED' WHERE id=%s AND state!='REVOKED'", (peer_id,))
            db.execute("DELETE FROM federation.catalog WHERE peer_id=%s", (peer_id,))
            if peer["state"] == "CONNECTED":
                model.audit(db, "peer.disconnected", peer_id=peer_id)
            return
    destination = model.transport(peer)
    try:
        handshake(peer, destination)
        response = destination.call("/catalog")
        entries = response["entries"]
        if not isinstance(entries, list) or len(entries) > len(peer["imports"]):
            raise ContractError("Unexpected federation catalog size")
        expected = {model.global_id(peer_id, kind): kind for kind in peer["imports"]}
        verified = {}
        for entry in entries:
            check("federation-capability", entry)
            ref = entry["reference"]
            expiry = datetime.fromisoformat(entry["expiration"])
            if (ref in verified or ref not in expected or not now() < expiry <= now() + timedelta(seconds=30)
                or entry != model.record_capability(peer_id, peer["region"], expected[ref], expiry)):
                raise ContractError("Catalog binding denied")
            verified[ref] = (entry, expiry)
    except (ClientError, ContractError, KeyError, TypeError, ValueError):
        with model.db() as db:
            if peer["state"] == "CONNECTED":
                model.audit(db, "peer.disconnected", peer_id=peer_id)
            db.execute("""UPDATE federation.peers SET state='DEGRADED',failures=failures+1,updated_at=now()
                          WHERE id=%s AND state!='REVOKED' AND fingerprint=%s""", (peer_id, peer["fingerprint"]))
        return
    with model.db() as db:
        changed = db.execute("""
            UPDATE federation.peers SET state='CONNECTED',last_seen=now(),updated_at=now(),latency_ms=%s
            WHERE id=%s AND state!='REVOKED' AND fingerprint=%s RETURNING id
        """, (int((monotonic() - start)*1000), peer_id, peer["fingerprint"])).fetchone()
        if changed:
            old_refs = {row["reference"] for row in db.execute(
                "SELECT reference FROM federation.catalog WHERE peer_id=%s", (peer_id,)).fetchall()}
            if old_refs != verified.keys():
                model.audit(db, "catalog.updated", peer_id=peer_id)
            db.execute("DELETE FROM federation.catalog WHERE peer_id=%s", (peer_id,))
            if verified:
                with db.cursor() as cursor:
                    cursor.executemany("INSERT INTO federation.catalog VALUES (%s,%s,%s,%s)",
                                       [(peer_id, ref, Jsonb(entry), expiry)
                                        for ref, (entry, expiry) in verified.items()])
            if peer["state"] != "CONNECTED":
                model.audit(db, "peer.verified", peer_id=peer_id)


def finish(db, row, state, *, value=None, reference=None, error=None):
    db.execute("""
        UPDATE federation.outgoing SET state=%s,result=%s,result_reference=%s,error=%s,
        document=document #- '{artifact,data}', updated_at=now() WHERE id=%s
    """, (state, Jsonb(value) if value is not None else None, Jsonb(reference) if reference else None, error, row["id"]))
    model.audit(db, f"execution.{state.lower()}", peer_id=row["peer_id"], run=row["id"], correlation=row["correlation_id"])
    if reference:
        model.audit(db, "transfer.verified", peer_id=row["peer_id"], run=row["id"], correlation=row["correlation_id"])
    telemetry.export(row, state)


def verified_status(response, row):
    check("federation-status", response)
    doc = row["document"]
    identity = uuid5(model.NAMESPACE, f"{doc['origin_instance_id']}:{row['id']}")
    expected = (doc["origin_instance_id"], row["peer_id"], str(row["id"]), str(identity), str(row["correlation_id"]))
    actual = tuple(response[key] for key in ("origin_instance_id", "target_instance_id", "execution_id",
                                            "remote_workflow_id", "correlation_id"))
    if actual != expected:
        raise ContractError("Unexpected remote execution identity")
    return response["status"], identity


def receive_events(db, destination, path, row):
    cursor = row["event_cursor"]
    entries = destination.call(f"{path}/events/{cursor}")["items"]
    if not isinstance(entries, list) or len(entries) > 16:
        raise ContractError("Federation event page exceeds its limit")
    records = []
    for item in entries:
        sequence, event = item["sequence"], item["event"]
        check("federation-event", event)
        if (type(sequence) is not int or not cursor < sequence < 2**63
            or event["event"] not in model.EVENT_BRIDGE or event["instance_id"] != row["peer_id"]
            or event.get("peer_id") != row["document"]["origin_instance_id"]
            or event.get("correlation_id") != str(row["correlation_id"])
            or not now() - timedelta(minutes=2) < datetime.fromisoformat(event["timestamp"]) < now() + timedelta(seconds=15)):
            raise ContractError("Event sequence, freshness or scope denied")
        records.append((row["peer_id"], row["id"], event["message_id"], sequence, event["event"], event["timestamp"]))
        cursor = sequence
    if records:
        with db.cursor() as cursor_object:
            cursor_object.executemany("""INSERT INTO federation.remote_events VALUES (%s,%s,%s,%s,%s,%s)
                                         ON CONFLICT DO NOTHING""", records)
        db.execute("UPDATE federation.outgoing SET event_cursor=%s WHERE id=%s", (cursor, row["id"]))


def outgoing(execution):
    with model.db() as db:
        row = db.execute("""
            SELECT j.*,w.status AS root_status FROM federation.outgoing j
            JOIN federation.local_workflows w ON w.id=j.workflow_id
            WHERE j.id=%s AND j.state IN ('QUEUED','RUNNING') FOR UPDATE OF j SKIP LOCKED
        """, (execution,)).fetchone()
        if not row:
            return
        if row["valid_until"] <= now():
            finish(db, row, "CANCELLED" if row["root_status"] == "CANCELLED" else "FAILED",
                   error="federation-deadline")
            return
        doc = row["document"]
        path = f"/executions/{execution}"
        try:
            peer = model.peer(db, row["peer_id"])
            destination = model.transport(peer)
            if row["root_status"] in {"CANCELLED", "FAILED"}:
                if row["remote_workflow_id"] or row["tries"]:
                    handshake(peer, destination)
                    try:
                        destination.call(path + "/cancel", method="POST")
                    except ClientError as exc:
                        if exc.status != 404:
                            raise
                finish(db, row, "CANCELLED")
                return
            if row["remote_workflow_id"]:
                response = destination.call(path)
            else:
                entry = db.execute("""SELECT 1 FROM federation.catalog
                                      WHERE peer_id=%s AND reference=%s AND expires_at>now()""",
                                   (row["peer_id"], doc["capability_reference"])).fetchone()
                if not entry:
                    raise ClientError(503)
                response = destination.call("/executions", method="POST", body=doc)
            state, identity = verified_status(response, row)
            if row["remote_workflow_id"]:
                receive_events(db, destination, path, row)
            if state == "COMPLETED":
                transfer = destination.call(path + "/result")
                kind = row["worker"].removeprefix("fed-proxy-")
                value = model.verify_artifact(transfer, row["peer_id"], doc["origin_instance_id"], row["workflow_id"],
                                              model.RUNTIME[kind]["output_schema"])
                db.execute("SELECT id FROM federation.peers WHERE id=%s FOR SHARE", (peer["id"],))
                if model.peer(db, peer["id"])["fingerprint"] != peer["fingerprint"]:
                    raise HTTPException(403, "Peer identity changed while verifying result")
                finish(db, row, state, value=value, reference={k: v for k, v in transfer.items() if k != "data"})
            elif state in model.TERMINAL:
                finish(db, row, state, error="remote-execution-terminated")
            else:
                db.execute("""UPDATE federation.outgoing SET state='RUNNING',remote_workflow_id=%s,
                              next_at=now()+interval '0.6 seconds',updated_at=now() WHERE id=%s""", (identity, execution))
            if not row["remote_workflow_id"]:
                model.audit(db, "execution.accepted", peer_id=row["peer_id"], run=row["id"],
                            correlation=row["correlation_id"])
            if row["tries"] and not row["reconciled"]:
                db.execute("UPDATE federation.outgoing SET reconciled=true WHERE id=%s", (execution,))
                model.audit(db, "execution.reconciled", peer_id=row["peer_id"], run=row["id"],
                            correlation=row["correlation_id"])
        except (ContractError, KeyError, TypeError, ValueError, HTTPException):
            finish(db, row, "FAILED", error="federation-policy-or-validation")
        except ClientError as exc:
            if exc.status not in {409, 429, 500, 502, 503, 504}:
                finish(db, row, "FAILED", error="remote-authorization-or-scope")
            else:
                delay = min(3.0, 0.4 * 2 ** min(row["tries"], 4)) + execution.int % 17 / 100
                db.execute("""UPDATE federation.outgoing SET tries=tries+1,next_at=%s,updated_at=now()
                              WHERE id=%s""", (now() + timedelta(seconds=delay), execution))


def incoming(peer_id, execution):
    with model.db() as db:
        peer = db.execute("SELECT state FROM federation.peers WHERE id=%s FOR UPDATE", (peer_id,)).fetchone()
        row = db.execute("SELECT * FROM federation.incoming WHERE peer_id=%s AND id=%s FOR UPDATE SKIP LOCKED",
                         (peer_id, execution)).fetchone()
        if not row or row["cancelled"]:
            return
        if peer["state"] == "REVOKED" or row["deadline_at"] <= now():
            if row["submitted"]:
                model.runtime().cancel(str(row["runtime_id"]))
            db.execute("""UPDATE federation.incoming SET cancelled=true,document=document #- '{artifact,data}'
                          WHERE peer_id=%s AND id=%s""", (peer_id, execution))
            model.audit(db, "execution.cancelled", peer_id=peer_id, run=row["runtime_id"],
                        correlation=row["correlation_id"])
        elif not row["submitted"]:
            capability = row["document"]["capability_reference"]
            kind = next(kind for kind in model.RUNTIME if model.global_id(model.own()["instance_id"], kind) == capability)
            model.peer(db, peer_id)
            model.submit_pending(db, row, kind)


def schedules():
    with model.db() as db:
        db.execute("DELETE FROM federation.nonces WHERE valid_until < now()")
        db.execute("DELETE FROM federation.catalog WHERE expires_at < now()")
        db.execute("""UPDATE federation.outgoing SET result=NULL WHERE result IS NOT NULL
                      AND valid_until < now()""")
        db.execute("""UPDATE federation.incoming SET document=NULL WHERE document IS NOT NULL AND access_until<now()
                      AND (submitted OR cancelled)""")
        send = db.execute("""SELECT id FROM federation.outgoing WHERE state IN ('QUEUED','RUNNING')
                             AND next_at<=now() ORDER BY next_at LIMIT 8""").fetchall()
        receive = db.execute("""SELECT i.id,i.peer_id FROM federation.incoming i JOIN federation.peers p ON p.id=i.peer_id
                                WHERE NOT i.cancelled AND (NOT i.submitted OR (p.state='REVOKED' AND i.access_until>now()))
                                ORDER BY i.created_at LIMIT 8""").fetchall()
    return send, receive


async def observe():
    while True:
        await batch(refresh, [(identity,) for identity in model.config()["peers"]])
        await asyncio.sleep(3)


async def batch(operation, arguments):
    results = await asyncio.gather(*(asyncio.to_thread(operation, *args) for args in arguments), return_exceptions=True)
    for result in results:
        if isinstance(result, Exception) and not isinstance(result, (ClientError, HTTPException)):
            log.warning("Federation reconciliation deferred (%s)", type(result).__name__)


async def run():
    observer = asyncio.create_task(observe())
    try:
        while True:
            try:
                send, receive = await asyncio.to_thread(schedules)
                await asyncio.gather(batch(outgoing, [(row["id"],) for row in send]),
                                     batch(incoming, [(row["peer_id"], row["id"]) for row in receive]))
            except Exception as exc:
                log.warning("Federation queue unavailable (%s)", type(exc).__name__)
            await asyncio.sleep(0.35)
    finally:
        observer.cancel()
        await asyncio.gather(observer, return_exceptions=True)
