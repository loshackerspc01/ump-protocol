"""Persist requests and reconcile eligible Runtime waits without executing candidates."""

import asyncio
from contextlib import asynccontextmanager
import logging
from uuid import uuid4

from fastapi import Depends, Header, HTTPException
import psycopg
from psycopg.types.json import Jsonb

from services.common import api, connect, read_document
from services.contracts import check
from services.distributed.auth import authenticate, principals
from services.distributed.wire import now
from .design import VERSIONS, automatic_request, bundle, deadline, design, fingerprint, signature
from .resolver import resolve
from .store import event, get_request, lock, update_request

ROLE = "ump_factory"
log = logging.getLogger(__name__)


def catalog(db):
    return [row["manifest"] for row in db.execute("""
        SELECT manifest FROM (
          SELECT manifest, service_id, version FROM distributed.bindings
          UNION ALL SELECT manifest, service_id, version FROM factory.active_bindings
        ) AS catalog ORDER BY string_to_array(version, '.')::integer[] DESC, service_id COLLATE "C"
    """).fetchall()]


def insert(db, document):
    lock(db, document["capability_id"] + "/" + document["service_version"])
    prior = db.execute("SELECT * FROM factory.requests WHERE id = %s",
                       (document["capability_request_id"],)).fetchone()
    if prior is not None:
        if prior["document"] != document:
            raise HTTPException(409, "Capability request ID already belongs to another document")
        return prior
    existing = db.execute("""
        SELECT * FROM factory.requests WHERE capability = %s AND version = %s
        AND state IN ('REQUESTED','DISCOVERING','PROVISIONING','AVAILABLE')
    """, (document["capability_id"], document["service_version"])).fetchone()
    if existing:
        return existing
    record = db.execute("""
        INSERT INTO factory.requests (id, capability, version, document, state, deadline)
        VALUES (%s,%s,%s,%s,'REQUESTED',%s) RETURNING *
    """, (document["capability_request_id"], document["capability_id"], document["service_version"],
          Jsonb(document), deadline(document))).fetchone()
    event(db, document, "factory.requested", "REQUESTED")
    return record


def add_waits(db):
    rows = db.execute("""
        SELECT w.* FROM factory.waiting w LEFT JOIN factory.subscriptions s
        ON w.workflow_id=s.workflow_id AND w.task_id=s.task_id
        LEFT JOIN factory.requests prior ON s.request_id=prior.id
        WHERE (s.request_id IS NULL OR prior.state IN ('EXPIRED','CANCELLED'))
              AND w.deadline > now() AND w.source_schema = %s
        ORDER BY w.deadline LIMIT 8
    """, (signature()["dependencies"]["source"],)).fetchall()
    for row in rows:
        version = row["version"] or "1.0.0"
        if version not in VERSIONS or row["target_service"] not in {None, VERSIONS[version]}:
            continue
        record = insert(db, automatic_request(row, uuid4(), version))
        db.execute("""
            INSERT INTO factory.subscriptions VALUES (%s,%s,%s)
            ON CONFLICT (workflow_id,task_id) DO UPDATE SET request_id=excluded.request_id
        """, (row["workflow_id"], row["task_id"], record["id"]))


def reconcile():
    with connect(ROLE) as db:
        if not db.execute("SELECT pg_try_advisory_xact_lock(721078031) AS claimed").fetchone()["claimed"]:
            return
        add_waits(db)
        ids = db.execute("""
            SELECT id FROM factory.requests WHERE state IN ('REQUESTED','PROVISIONING')
            ORDER BY (document->>'priority')::int DESC, created_at LIMIT 16
        """).fetchall()
    for entry in ids:
        with connect(ROLE) as db:
            lock(db, entry["id"])
            record = get_request(db, str(entry["id"]))
            document = record["document"]
            if record["state"] not in {"REQUESTED", "PROVISIONING"}:
                continue
            deployment = db.execute("SELECT state FROM factory.deployments WHERE request_id = %s", (record["id"],)).fetchone()
            if record["state"] == "PROVISIONING" and deployment and deployment["state"] == "READY":
                update_request(db, record, "AVAILABLE", "capability.available")
            elif record["deadline"] <= now():
                update_request(db, record, "EXPIRED", "capability.expired")
            elif record["state"] == "REQUESTED":
                update_request(db, record, "DISCOVERING", "capability.resolving")
                requested = {key: document[key] for key in (*signature(), "service_version")}
                match, _ = resolve(catalog(db), requested)
                if match != "missing":
                    update_request(db, record, "EXISTING_CAPABILITY_FOUND", "capability.existing_found")
                    continue
                update_request(db, record, "PROVISIONING", "capability.provisioning")
                event(db, document, "factory.design_started", "designing")
                spec = design(document)
                event(db, document, "factory.design_completed", "designed")
                event(db, document, "factory.generation_started", "generating")
                files, provenance = bundle(spec)
                db.execute("""
                    INSERT INTO factory.candidates (request_id, specification, bundle, digest, provenance)
                    VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING
                """, (record["id"], Jsonb(spec), Jsonb(files), fingerprint(files), Jsonb(provenance)))
                event(db, document, "factory.generation_completed", "generated")
            else:
                rejected = db.execute("""
                    SELECT EXISTS (SELECT FROM factory.validations WHERE request_id=%s AND NOT passed)
                        OR EXISTS (SELECT FROM factory.approvals WHERE request_id=%s AND NOT granted) AS rejected
                """, (record["id"], record["id"])).fetchone()["rejected"]
                build = db.execute("SELECT state,attempts,lease_until FROM factory.builds WHERE request_id=%s",
                                   (record["id"],)).fetchone()
                exhausted = build and build["attempts"] >= document["generation_budget"]["builds"] and (
                    build["state"] == "FAILED" or (build["state"] == "BUILDING" and build["lease_until"] <= now())
                )
                if rejected or exhausted:
                    update_request(db, record, "FAILED", "capability.failed")
                elif "workflow_id" in document and deployment is None and not db.execute("""
                    SELECT 1 FROM factory.subscriptions s JOIN factory.waiting w USING (workflow_id,task_id)
                    WHERE s.request_id=%s
                """, (record["id"],)).fetchone():
                    update_request(db, record, "CANCELLED", "capability.cancelled")


@asynccontextmanager
async def lifespan(app):
    async def run():
        while True:
            try:
                await asyncio.to_thread(reconcile)
            except (psycopg.OperationalError, HTTPException):
                log.warning("Factory will retry reconciliation")
            await asyncio.sleep(0.4)

    task = asyncio.create_task(run())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


app = api("UMP Factory", lifespan=lifespan)


def actor(authorization: str = Header(default="")):
    return authenticate(authorization, principals())


@app.get("/healthz")
def health():
    with connect(ROLE) as db:
        db.execute("SELECT 1 FROM factory.requests LIMIT 1")
    return {"status": "ok"}


@app.post("/resolve")
def find(document: dict = Depends(read_document), principal: str = Depends(actor)):
    with connect(ROLE) as db:
        outcome, manifests = resolve(catalog(db), document)
    return {"outcome": outcome, "manifests": manifests}


@app.post("/requests")
def submit(document: dict = Depends(read_document), principal: str = Depends(actor)):
    design(document)
    if document["requested_by"] != principal or "workflow_id" in document or "task_id" in document:
        raise HTTPException(403, "Workflow-linked requests are created by Runtime reconciliation")
    with connect(ROLE) as db:
        count = db.execute("""
            SELECT count(*) AS n FROM factory.requests
            WHERE state IN ('REQUESTED','PROVISIONING') AND document->>'requested_by'=%s
        """, (principal,)).fetchone()["n"]
        if count >= 2:
            raise HTTPException(429, "Factory request quota exceeded")
        record = insert(db, document)
    return {"request_id": record["id"], "state": record["state"]}


@app.get("/waiting/{workflow_id}/{task_id}")
def waiting(workflow_id: str, task_id: str, principal: str = Depends(actor)):
    check("uuid", workflow_id)
    check("identifier", task_id)
    with connect(ROLE) as db:
        row = db.execute("""
            SELECT s.request_id FROM factory.subscriptions s JOIN factory.waiting w USING (workflow_id,task_id)
            WHERE s.workflow_id=%s AND s.task_id=%s AND w.owner=%s
        """, (workflow_id, task_id, principal)).fetchone()
    if not row:
        raise HTTPException(404, "No waiting request")
    return row


def owned(record, principal):
    if record["document"]["requested_by"] != principal:
        raise HTTPException(404, "Unknown capability request")


@app.get("/requests/{request_id}")
def status(request_id: str, principal: str = Depends(actor)):
    with connect(ROLE) as db:
        record = get_request(db, request_id)
        owned(record, principal)
        evidence = {}
        for section, table in (("candidate", "candidates"), ("build", "builds"), ("validation", "validations"),
                               ("approval", "approvals"), ("deployment", "deployments")):
            columns = "*"
            if section == "validation":
                columns = "request_id,image_digest,digest,passed,recorded_at,report #- '{security,sbom}' AS report"
            row = db.execute(f"SELECT {columns} FROM factory.{table} WHERE request_id=%s", (request_id,)).fetchone()
            if row:
                evidence[section] = {key: value for key, value in row.items() if key not in {"bundle", "signature", "lease_id"}}
    return {"state": record["state"], "request_id": request_id, **evidence}


@app.get("/requests/{request_id}/sbom")
def sbom(request_id: str, principal: str = Depends(actor)):
    with connect(ROLE) as db:
        owned(get_request(db, request_id), principal)
        row = db.execute("SELECT report->'security'->'sbom' AS value FROM factory.validations WHERE request_id=%s",
                         (request_id,)).fetchone()
    if not row or row["value"] is None:
        raise HTTPException(404, "No image inventory is available")
    return row["value"]


@app.post("/requests/{request_id}/cancel")
def cancel(request_id: str, principal: str = Depends(actor)):
    with connect(ROLE) as db:
        lock(db, request_id)
        record = get_request(db, request_id)
        owned(record, principal)
        if record["state"] == "CANCELLED":
            return {"state": "CANCELLED"}
        live = db.execute("SELECT 1 FROM factory.deployments WHERE request_id=%s", (request_id,)).fetchone()
        if live:
            raise HTTPException(409, "A claimed deployment must be revoked by its controller")
        update_request(db, record, "CANCELLED", "capability.cancelled")
    return {"state": "CANCELLED"}
