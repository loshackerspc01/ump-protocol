"""Policy-checked deployment intent, attestation and Registry activation."""

import json
from time import monotonic, sleep
from uuid import uuid4

from fastapi import Depends, Header, HTTPException
from psycopg.types.json import Jsonb

from services.common import api, connect, read_document
from services.distributed.auth import call
from . import oci
from .inspection import container_evidence
from .policy import authorized
from .store import event, get_request, lock, operator, verified_candidate

ROLE = "ump_controller"
app = api("UMP Deployment Controller")


def authenticator(authorization: str = Header(default="")):
    return operator(authorization, "deployment-operator")


def get_deployment(db, request_id):
    return db.execute("SELECT * FROM factory.deployments WHERE request_id=%s", (request_id,)).fetchone()


@app.get("/healthz")
def health():
    with connect(ROLE) as db:
        db.execute("SELECT 1 FROM factory.deployments LIMIT 1")
    return {"status": "ok"}


@app.post("/deployments/{request_id}/claim")
def claim(request_id: str, _: str = Depends(authenticator)):
    with connect(ROLE) as db:
        lock(db, request_id)
        record = get_request(db, request_id, active=True)
        existing = get_deployment(db, request_id)
        if existing and existing["state"] == "READY":
            return existing
        if existing and existing["state"] not in {"DEPLOYING", "HEALTH_CHECKING"}:
            raise HTTPException(409, "Deployment was closed")
        decision = authorized(db, record)
        manifest = verified_candidate(db, request_id)["specification"]["manifest"]
        if existing is None:
            if db.execute("""
                SELECT 1 FROM factory.deployments WHERE manifest->>'service_id'=%s AND manifest->>'service_version'=%s
            """, (manifest["service_id"], manifest["service_version"])).fetchone():
                raise HTTPException(409, "Deployment identity has already been used")
            existing = db.execute("""
                INSERT INTO factory.deployments (request_id,deployment_id,image_digest,config_digest,manifest,state)
                VALUES (%s,%s,%s,%s,%s,'DEPLOYING') RETURNING *
            """, (request_id, uuid4(), decision["image_digest"], decision["config_digest"], Jsonb(manifest))).fetchone()
            event(db, record["document"], "deployment.requested", "deploying", source="controller",
                  image_digest=decision["image_digest"])
    # Promotion is content-addressed and safely repeatable after partial failure.
    oci.promote(existing["image_digest"], request_id)
    return existing


def verify_live(manifest):
    host = "factory-" + manifest["service_id"]
    limit = monotonic() + 20
    while monotonic() < limit:
        try:
            healthy, status = call(host, "/healthz")
            code, identity = call(host, "/identity")
            if healthy == 200 and code == 200 and json.loads(identity) == {
                "service_id": manifest["service_id"], "service_version": manifest["service_version"]
            }:
                return
        except (OSError, ValueError):
            pass
        sleep(0.25)
    raise HTTPException(409, "Health and authenticated transport readiness could not be confirmed")


@app.post("/deployments/{request_id}/confirm")
def confirm(request_id: str, body: dict = Depends(read_document), _: str = Depends(authenticator)):
    with connect(ROLE) as db:
        lock(db, request_id)
        record = get_request(db, request_id, active=True)
        deployment = get_deployment(db, request_id)
        if not deployment or deployment["state"] not in {"DEPLOYING", "HEALTH_CHECKING", "READY"}:
            raise HTTPException(409, "The deployment was not claimed")
        manifest = deployment["manifest"]
        try:
            container_id = container_evidence(body, deployment["config_digest"], deployment["image_digest"],
                                              validation=False, service=manifest["service_id"])
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(409, "Engine evidence did not match the authorized profile") from exc
        if deployment["container_id"] and deployment["container_id"] != container_id:
            raise HTTPException(409, "Another container already owns this deployment")
        if deployment["state"] == "READY":
            return deployment
        decision = authorized(db, record)
        if deployment["image_digest"] != decision["image_digest"]:
            raise HTTPException(409, "Approved digest differs from the deployment")
        oci.image(oci.APPROVED, decision["image_digest"])
        if deployment["state"] == "DEPLOYING":
            db.execute("""
                UPDATE factory.deployments SET state='HEALTH_CHECKING',container_id=%s,updated_at=now() WHERE request_id=%s
            """, (container_id, request_id))
            event(db, record["document"], "deployment.started", "health-checking", source="controller",
                  image_digest=deployment["image_digest"])
    verify_live(manifest)
    with connect(ROLE) as db:
        lock(db, request_id)
        record = get_request(db, request_id, active=True)
        deployment = get_deployment(db, request_id)
        if deployment["container_id"] != container_id or deployment["state"] not in {"HEALTH_CHECKING", "READY"}:
            raise HTTPException(409, "Deployment changed during validation")
        if deployment["state"] != "READY":
            authorized(db, record)
            deployment = db.execute("""
                UPDATE factory.deployments SET state='READY',updated_at=now()
                WHERE request_id=%s RETURNING *
            """, (request_id,)).fetchone()
            event(db, record["document"], "deployment.healthy", "ready", source="controller", image_digest=deployment["image_digest"])
            event(db, record["document"], "service.activated", "ready", source="controller", image_digest=deployment["image_digest"])
    return deployment


@app.post("/deployments/{request_id}/{action}")
def deactivate(request_id: str, action: str, _: str = Depends(authenticator)):
    operations = {"revoke": ("REVOKED", "service.revoked"), "rollback": ("ROLLED_BACK", "deployment.rolled_back"),
                  "quarantine": ("REVOKED", "deployment.quarantined"), "retire": ("RETIRED", "service.retired")}
    if action not in operations:
        raise HTTPException(404, "Unknown deployment operation")
    target, kind = operations[action]
    with connect(ROLE) as db:
        lock(db, request_id)
        record = get_request(db, request_id)
        deployment = get_deployment(db, request_id)
        if not deployment:
            raise HTTPException(404, "Unknown deployment")
        already = deployment["state"] == target
        permitted = {"DEPLOYING", "HEALTH_CHECKING", "READY", "DEGRADED", "DRAINING", "UNHEALTHY"}
        if action == "retire":
            permitted = {"STOPPED", "ROLLED_BACK", "REVOKED"}
        if not already and deployment["state"] not in permitted:
            raise HTTPException(409, "Disallowed deployment transition")
        if not already and action == "rollback" and not db.execute("""
            SELECT 1 FROM factory.active_bindings WHERE capability=%s AND deployment_id<>%s
                AND string_to_array(version, '.')::int[] < string_to_array(%s, '.')::int[]
        """, (record["capability"], deployment["deployment_id"], record["version"])).fetchone():
            raise HTTPException(409, "No earlier authorized deployment is available")
        if not already:
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 721078032))", (deployment["image_digest"],))
            deployment = db.execute("""
                UPDATE factory.deployments SET state=%s,updated_at=now() WHERE request_id=%s RETURNING *
            """, (target, request_id)).fetchone()
            event(db, record["document"], kind, target, source="controller", image_digest=deployment["image_digest"])
    if action == "retire":
        oci.forget_approved(deployment["image_digest"])
    return deployment
