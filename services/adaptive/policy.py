"""Separate human approval boundary. The coordinator has no credentials here."""

import json
from uuid import UUID

from fastapi import Depends, Header, HTTPException
from psycopg.types.json import Jsonb
from services.common import api, read_document, secret
from services.contracts import check
from services.distributed.auth import authenticate
from services.distributed.wire import now

from . import model, store

app = api("UMP Adaptive Promotion Policy")


def operator(authorization: str = Header(default="")):
    return authenticate(authorization, json.loads(secret("adaptive-policy/operators.json")))


@app.get("/healthz")
def health():
    with store.db(store.POLICY) as connection:
        connection.execute("SELECT 1 FROM adaptive.activations LIMIT 1")
    return {"status": "ok"}


def decide(action, proposal_id, document, actor):
    check("adaptive-decision", document)
    with store.db(store.POLICY) as connection:
        experiment = connection.execute("""
            SELECT x.*,e.report,e.evidence_digest FROM adaptive.experiments x
            JOIN adaptive.evaluations e ON x.id=e.experiment_id WHERE x.id=%s AND x.proposal_id=%s
        """, (document["experiment_id"], proposal_id)).fetchone()
        if not experiment:
            raise HTTPException(409, "Independent evaluation is required")
        owner = experiment["owner"]
        store.lock(connection, owner)
        proposal = store.scoped(connection, "proposals", proposal_id, owner)
        check("adaptive-report", experiment["report"])
        if (experiment["evidence_digest"] != document["evidence_digest"] or
                model.fingerprint(experiment["report"]) != experiment["evidence_digest"] or
                document["revision"] != proposal["candidate"]["revision"] or
                not model.equivalent(proposal["baseline"], proposal["candidate"])):
            raise HTTPException(409, "Approval must bind the exact candidate and verified evidence")
        active = store.active(connection, owner)
        revoked = connection.execute("""
            SELECT 1 FROM adaptive.decisions d JOIN adaptive.proposals p ON p.id=d.proposal_id
            WHERE d.owner=%s AND p.candidate=%s AND d.action='ROLLED_BACK'
        """, (owner, Jsonb(proposal["candidate"]))).fetchone()
        regression = None
        if action == "PROMOTED":
            if (revoked or proposal["expires_at"] <= now() or experiment["state"] != "COMPLETED"
                or experiment["report"]["result"] != "PASS" or not all(experiment["report"]["criteria"].values())):
                raise HTTPException(409, "This candidate is ineligible for promotion")
            if active:
                if active["proposal_id"] == proposal_id and active["experiment_id"] == experiment["id"]:
                    return {"action": action, "revision": 2, "idempotent": True}
                raise HTTPException(409, "A procedure is already active")
            connection.execute("""
                INSERT INTO adaptive.activations(owner,proposal_id,experiment_id,generation) VALUES (%s,%s,%s,1)
            """, (owner, proposal_id, experiment["id"]))
            store.audit(connection, owner, "optimization.approved", proposal_id)
        else:
            if not active:
                if revoked:
                    return {"action": action, "revision": 1, "idempotent": True}
                raise HTTPException(409, "No promoted optimization")
            if active["proposal_id"] != proposal_id or active["experiment_id"] != experiment["id"]:
                raise HTTPException(409, "Rollback must reference the active evaluation")
            regression = store.regression(connection, owner, proposal_id, active["activated_at"])
            if not regression and document["reason"] != "operator-revocation":
                raise HTTPException(409, "Recorded regression or explicit revocation required")
            connection.execute("DELETE FROM adaptive.activations WHERE owner=%s", (owner,))
        connection.execute("""
            INSERT INTO adaptive.decisions(owner,actor,proposal_id,experiment_id,action,evidence_digest,reason)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
        """, (owner, actor, proposal_id, experiment["id"], action, document["evidence_digest"], document["reason"]))
        store.audit(connection, owner, f"optimization.{action.lower()}", proposal_id)
        return {"action": action, "revision": 2 if action == "PROMOTED" else 1,
                "regression_workflow": regression["id"] if regression else None}


@app.post("/v1/adaptive/optimizations/{proposal_id}/promote")
def promote(proposal_id: UUID, document=Depends(read_document), actor=Depends(operator)):
    return decide("PROMOTED", proposal_id, document, actor)


@app.post("/v1/adaptive/optimizations/{proposal_id}/rollback")
def rollback(proposal_id: UUID, document=Depends(read_document), actor=Depends(operator)):
    return decide("ROLLED_BACK", proposal_id, document, actor)
