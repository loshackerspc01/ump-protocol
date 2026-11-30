"""Independent human approval bound to an immutable build and validation."""

from datetime import datetime
from hashlib import sha256
from hmac import compare_digest, new

from fastapi import Depends, Header, HTTPException
from psycopg.types.json import Jsonb

from services.common import api, connect, json_bytes, read_document, secret
from services.contracts import check
from services.distributed.wire import now, stamp
from .design import POLICY, fingerprint
from .store import event, get_build, get_request, lock, operator, verified_candidate

ROLE = "ump_policy"
app = api("UMP Factory Policy")


def authenticator(authorization: str = Header(default="")):
    return operator(authorization, "operator")


def signed_bytes(decision):
    return new(secret("approval/signing-key").encode(), json_bytes(decision), sha256).hexdigest()


def review_record(db, record):
    request_id = record["id"]
    built = get_build(db, request_id)
    candidate = verified_candidate(db, request_id)
    validated = db.execute("SELECT * FROM factory.validations WHERE request_id=%s", (request_id,)).fetchone()
    if (not validated or not validated["passed"] or validated["image_digest"] != built["image_digest"]
        or validated["digest"] != fingerprint(validated["report"]) or validated["report"]["policy_version"] != POLICY):
        raise HTTPException(409, "A passing independent report for the built digest is required")
    decision = {
        "request_id": str(request_id), "image_digest": built["image_digest"], "config_digest": built["config_digest"], "base_digest": built["base_digest"],
        "candidate_digest": candidate["digest"], "validation_digest": validated["digest"],
        "specification_digest": fingerprint(candidate["specification"]), "environment": "compose-trusted",
        "policy_version": POLICY, "reviewer": "operator", "permissions": record["document"]["required_permissions"],
        "expires_at": stamp(record["deadline"]),
    }
    check("factory-approval", decision)
    return decision


def authorized(db, record):
    decision = review_record(db, record)
    prior = db.execute("SELECT * FROM factory.approvals WHERE request_id=%s", (record["id"],)).fetchone()
    if (not prior or not prior["granted"] or prior["decision"] != decision
        or not compare_digest(prior["signature"], signed_bytes(decision))
        or datetime.fromisoformat(decision["expires_at"]) <= now()):
        raise HTTPException(403, "Exact, current human approval is required")
    return decision


@app.get("/healthz")
def health():
    with connect(ROLE) as db:
        db.execute("SELECT 1 FROM factory.approvals LIMIT 1")
    return {"status": "ok"}


@app.post("/approvals/{request_id}")
def approve(request_id: str, body: dict = Depends(read_document), reviewer: str = Depends(authenticator)):
    if set(body) != {"image_digest", "grant"} or type(body["grant"]) is not bool:
        raise HTTPException(422, "Supply an exact image_digest and a boolean grant")
    with connect(ROLE) as db:
        lock(db, request_id)
        record = get_request(db, request_id, active=True)
        decision = review_record(db, record)
        if body["image_digest"] != decision["image_digest"]:
            raise HTTPException(409, "Approval digest differs from validated OCI image")
        prior = db.execute("SELECT granted FROM factory.approvals WHERE request_id=%s", (request_id,)).fetchone()
        if prior and prior["granted"] != body["grant"]:
            raise HTTPException(409, "Approval is immutable. Revoke authorized deployments through the controller")
        if prior is None:
            db.execute("""
                INSERT INTO factory.approvals (request_id,decision,signature,granted)
                VALUES (%s,%s,%s,%s)
            """, (request_id, Jsonb(decision), signed_bytes(decision), body["grant"]))
            event(db, record["document"], "policy.evaluated", "validated", source="policy", image_digest=body["image_digest"])
            event(db, record["document"], "approval.granted" if body["grant"] else "approval.denied",
                  "approved" if body["grant"] else "rejected", source="policy", image_digest=body["image_digest"])
    return decision | {"granted": body["grant"]}
