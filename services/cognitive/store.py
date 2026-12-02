"""Cognitive durability, leases and an append-only operational timeline."""

from datetime import timedelta
from hashlib import sha256
import os
from uuid import uuid4

from fastapi import HTTPException
from psycopg import sql
from psycopg.types.json import Jsonb

from services.common import connect, json_bytes
from services.contracts import check
from services.distributed.wire import envelope, now, validate_text

ROLE = "ump_cognitive"
TERMINAL = {"COMPLETED", "PARTIALLY_COMPLETED", "FAILED", "CANCELLED", "EXPIRED"}
ACTIVE = {"RECEIVED", "INTERPRETING", "CONTEXT_RETRIEVAL", "PLANNING", "SUBMITTING", "EXECUTING",
          "WAITING_CAPABILITY", "WAITING_APPROVAL", "EVALUATING", "REPLANNING"}
TRANSITIONS = {
    "RECEIVED": {"INTERPRETING"},
    "INTERPRETING": {"WAITING_CLARIFICATION", "CONTEXT_RETRIEVAL"},
    "WAITING_CLARIFICATION": {"INTERPRETING"},
    "CONTEXT_RETRIEVAL": {"PLANNING", "WAITING_CLARIFICATION"},
    "PLANNING": {"SUBMITTING"},
    "SUBMITTING": {"EXECUTING"},
    "EXECUTING": {"WAITING_CAPABILITY", "WAITING_APPROVAL", "EVALUATING"},
    "WAITING_CAPABILITY": {"EXECUTING", "WAITING_APPROVAL", "EVALUATING"},
    "WAITING_APPROVAL": {"EXECUTING", "WAITING_CAPABILITY", "EVALUATING"},
    "EVALUATING": {"COMPLETED", "PARTIALLY_COMPLETED", "FAILED", "REPLANNING"},
    "REPLANNING": {"PLANNING"},
}
BUDGET = {"model_calls": 2, "input_tokens": 2048, "output_tokens": 128, "workflows": 2, "replans": 1,
          "tasks": 6, "rag_queries": 1, "cost_micros": 0, "seconds": 180}
METER = {key: 0 for key in ("model_calls", "input_reserved", "output_reserved", "input_actual", "output_actual",
                           "workflows", "replans", "rag_queries", "estimated_cost_micros")}
JSON_FIELDS = {"document", "meter", "objective", "decision", "model", "plan", "plan_signature",
               "evaluation", "evidence", "response", "approval"}
FIELDS = JSON_FIELDS | {"state", "next_tick", "lease", "lease_until", "cancel_requested", "revision", "reused"}


def open_db():
    return connect(ROLE)


def fingerprint(data):
    return sha256(json_bytes(data)).hexdigest()


def event(db, owner, kind, *, request=None, state, reason=None):
    fields = {}
    correlation = str(uuid4())
    request_id = None
    if request:
        request_id = request["id"]
        fields = {"request_id": str(request_id), "session_id": str(request["session_id"])}
        correlation = str(request["correlation_id"])
        if request.get("plan"):
            fields["workflow_id"] = request["plan"]["workflow"]["workflow_id"]
            fields["plan_id"] = request["plan"]["plan_id"]
    payload = {"state": state.lower()}
    if reason:
        payload["reason"] = reason
    record = envelope(kind, "cognitive", correlation, payload=payload, **fields)
    check("cognitive-event", record)
    db.execute("INSERT INTO cognitive.events(owner, request_id, envelope) VALUES (%s,%s,%s)",
               (owner, request_id, Jsonb(record)))
    db.execute("SELECT cognitive.relay(%s,%s,%s)", (record["message_id"], kind, Jsonb(record)))


def owned(db, owner, request_id, *, lock=False):
    check("uuid", request_id)
    statement = "SELECT * FROM cognitive.requests WHERE id=%s AND owner=%s"
    row = db.execute(statement + (" FOR UPDATE" if lock else ""), (request_id, owner)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown cognitive request")
    return row


def update(db, request, **values):
    if values.keys() - FIELDS:
        raise ValueError("Unknown cognitive column")
    fields = [sql.SQL("{}=%s").format(sql.Identifier(key)) for key in values]
    params = [Jsonb(val) if key in JSON_FIELDS and val is not None else val for key, val in values.items()]
    db.execute(sql.SQL("UPDATE cognitive.requests SET {}, updated_at=now() WHERE id=%s").format(sql.SQL(",").join(fields)),
               (*params, request["id"]))
    request.update(values)


def create(owner, document):
    check("cognitive-request", document)
    validate_text(document)
    if "document_id" in document and "document_text" in document:
        raise HTTPException(422, "Select either an owned document or inline text")
    canonical = fingerprint(document)
    clean = {"language": "es", "privacy": "private", "analysis_depth": "standard", "allow_provision": False,
             "retain_experience": False, "provider": "deterministic", "allow_fallback": False} | document
    if clean["privacy"] != "public" and clean["provider"] == "external":
        raise HTTPException(403, "Remote inference requires explicit public input classification")
    if clean["analysis_depth"] == "federated" and (
        os.environ.get("UMP_COGNITIVE_FEDERATION") != "1" or
        clean.get("federation_classification") != "public-synthetic" or
        clean["privacy"] != "public" or not clean.get("document_text", "").strip()
        or "document_id" in clean or "knowledge_query" in clean or clean["provider"] != "deterministic"
    ):
        raise HTTPException(403, "Federation requires explicit public inline text and the deterministic provider")
    budget = clean.get("resource_budget", BUDGET)
    with open_db() as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,721078039))", (clean["request_id"],))
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,721078040))", (owner,))
        current = db.execute("SELECT * FROM cognitive.requests WHERE id=%s", (clean["request_id"],)).fetchone()
        if current:
            if current["owner"] != owner or current["fingerprint"] != canonical:
                raise HTTPException(409, "Cognitive identifier conflict")
            return current
        counts = db.execute("""
            SELECT count(*) FILTER (WHERE state <> ALL(%s)) AS active,
                   count(*) FILTER (WHERE created_at>now()-interval '1 minute') AS recent
            FROM cognitive.requests WHERE owner=%s
        """, (list(TERMINAL), owner)).fetchone()
        if counts["active"] >= 6 or counts["recent"] >= 16:
            raise HTTPException(429, "Cognitive request quota exceeded")
        if "document_id" in clean and not db.execute("""
            SELECT 1 FROM cognitive.documents WHERE id=%s AND owner=%s AND expires_at>now()
        """, (clean["document_id"], owner)).fetchone():
            raise HTTPException(404, "Document unavailable")
        row = db.execute("""
            INSERT INTO cognitive.requests(id,owner,session_id,correlation_id,fingerprint,document,budget,meter,state,deadline)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'RECEIVED',%s) RETURNING *
        """, (clean["request_id"], owner, clean["session_id"], clean.get("correlation_id", str(uuid4())), canonical,
              Jsonb(clean), Jsonb(budget), Jsonb(METER), now() + timedelta(seconds=budget["seconds"]))).fetchone()
        event(db, owner, "cognitive.requested", request=row, state="received")
    return row


def claim():
    with open_db() as db:
        request = db.execute("""
            SELECT * FROM cognitive.requests
            WHERE state <> ALL(%s) AND (state=ANY(%s) OR cancel_requested OR deadline<=now())
              AND next_tick<=now() AND (lease_until IS NULL OR lease_until<=now())
            ORDER BY next_tick,created_at LIMIT 1 FOR UPDATE SKIP LOCKED
        """, (list(TERMINAL), list(ACTIVE))).fetchone()
        if request:
            update(db, request, lease=uuid4(), lease_until=now() + timedelta(seconds=75))
    return request


def locked(db, snapshot):
    row = owned(db, snapshot["owner"], str(snapshot["id"]), lock=True)
    if row["lease"] != snapshot["lease"] or row["lease_until"] is None or row["lease_until"] <= now():
        raise LostLease()
    return row


class LostLease(Exception):
    pass


def transition(db, row, state, kind=None, *, reason=None, delay=0.05, **values):
    if state != row["state"] and state not in TERMINAL and state not in TRANSITIONS.get(row["state"], set()):
        raise RuntimeError(f"Disallowed cognitive transition {row['state']} -> {state}")
    if state in TERMINAL:
        values["document"] = None
        if "plan" not in values and row["plan"]:
            values["plan"] = row["plan"] | {"workflow": row["plan"]["workflow"] | {
                "tasks": [task | {"payload": {}} for task in row["plan"]["workflow"]["tasks"]]
            }}
    update(db, row, state=state, next_tick=now() + timedelta(seconds=delay), lease=None, lease_until=None, **values)
    if kind:
        event(db, row["owner"], kind, request=row, state=state, reason=reason)


def cleanup():
    with open_db() as db:
        db.execute("DELETE FROM cognitive.documents WHERE expires_at<=now()")
        db.execute("DELETE FROM cognitive.memories WHERE expires_at<=now()")
        db.execute("DELETE FROM cognitive.requests WHERE state=ANY(%s) AND updated_at<now()-interval '7 days'", (list(TERMINAL),))
        db.execute("DELETE FROM cognitive.events WHERE request_id IS NULL AND created_at<now()-interval '7 days'")
