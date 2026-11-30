"""Durable evidence, audit events and shared admission predicates."""

from datetime import datetime, timedelta

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from services.common import secret
from services.contracts import check
from services.distributed.auth import authenticate
from services.distributed.wire import enqueue, envelope, now
from .design import CAPABILITY, VERSIONS, bundle, design, fingerprint

PUBLIC_STATES = {"AVAILABLE", "EXPIRED", "CANCELLED", "FAILED", "EXISTING_CAPABILITY_FOUND", "COMPOSITION_FOUND"}


def event(db, document, kind, state, *, source="factory", image_digest=None):
    fields = {key: document[key] for key in ("workflow_id", "task_id") if key in document}
    if image_digest:
        fields["image_digest"] = image_digest
    body = envelope(kind, source, document["correlation_id"], capability_request_id=document["capability_request_id"],
                    capability_id=document["capability_id"], payload={"state": state.lower().replace("_", "-")}, **fields)
    enqueue(db, f"ump.event.factory.{kind}", "factory-event", body)


def lock(db, request_id):
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 721078030))", (str(request_id),))


def get_request(db, request_id, *, active=False):
    check("uuid", request_id)
    record = db.execute("SELECT * FROM factory.requests WHERE id = %s", (request_id,)).fetchone()
    if not record:
        raise HTTPException(404, "Unknown capability request")
    if active and (record["state"] not in {"PROVISIONING", "AVAILABLE"}
                   or (record["state"] != "AVAILABLE" and record["deadline"] <= now())):
        raise HTTPException(409, "Capability request is not active")
    return record


def verified_candidate(db, request_id):
    row = db.execute("SELECT * FROM factory.candidates WHERE request_id = %s", (request_id,)).fetchone()
    if not row:
        raise HTTPException(409, "Candidate generation is pending")
    files, attestation = bundle(row["specification"])
    if row["bundle"] != files or row["provenance"] != attestation or row["digest"] != fingerprint(files):
        raise HTTPException(409, "Candidate is outside the repository-owned build recipe")
    return row


def get_build(db, request_id):
    row = db.execute("SELECT * FROM factory.builds WHERE request_id = %s", (request_id,)).fetchone()
    if not row or row["state"] != "BUILT":
        raise HTTPException(409, "A completed image build is required")
    return row


def operator(header, actor):
    return authenticate(header, {actor: secret("operator/token")})


def update_request(db, record, state, kind):
    transitions = {
        "REQUESTED": {"DISCOVERING", "CANCELLED", "EXPIRED"},
        "DISCOVERING": {"EXISTING_CAPABILITY_FOUND", "COMPOSITION_FOUND", "PROVISIONING", "FAILED"},
        "PROVISIONING": {"AVAILABLE", "CANCELLED", "FAILED", "EXPIRED"},
    }
    if state not in transitions.get(record["state"], ()):
        raise HTTPException(409, "Disallowed capability transition")
    db.execute("UPDATE factory.requests SET state = %s WHERE id = %s", (state, record["id"]))
    record["state"] = state
    event(db, record["document"], kind, state)
