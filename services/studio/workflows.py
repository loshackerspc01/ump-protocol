"""Studio drafts and validation using the existing UMP contracts and APIs."""

import math
from uuid import UUID, uuid5

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from services.contracts import ContractError, check
from services.distributed.wire import validate_text
from services.distributed.workflows import dag, validate_binding
from services.factory.design import signature
from ump.ai import UMPClient
from . import session

ID_NAMESPACE = UUID("374da35c-2807-429b-9a21-1f93e2f23570")


def audit(connection, actor, operation, resource=None, result="accepted"):
    connection.execute("INSERT INTO studio.audit(owner,operation,resource,result,actor) VALUES (%s,%s,%s,%s,%s)",
                       (actor.owner, operation, resource, result, actor.actor))


def client(actor):
    return UMPClient(session.upstream_tokens(actor.owner)["runtime"])


def validate(actor, specification, factory):
    tasks = dag(specification)
    bindings, errors, pending = {}, [], []
    api = client(actor)
    # Reuse the known, independently approved Factory contract to validate a waitable dependency.
    known = signature()
    for name, task in tasks.items():
        service = task.get("target_service")
        binding = api.capability(task["capability"], service=service, version=task.get("service_version"))
        if not binding and factory and task["capability"] == known["capability_id"] and service is None:
            binding = known
            pending.append(name)
        elif not binding:
            errors.append({"task_id": name, "message": "Compatible registered capability unavailable"})
        if binding:
            try:
                validate_binding(task, binding, bindings)
            except ContractError as exc:
                errors.append({"task_id": name, "message": str(exc)})
        bindings[name] = binding
    return {"valid": not errors, "pending": pending, "errors": errors}


def checked_draft(body):
    if body.keys() != {"draft_id", "revision", "title", "definition", "layout"} or type(body["revision"]) is not int:
        raise HTTPException(422, "Provide a draft identifier, revision, title, definition and layout")
    check("uuid", body["draft_id"])
    title = body["title"]
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 120:
        raise HTTPException(422, "Draft title must contain 1 to 120 characters")
    try:
        validate_text(body)
    except ValueError as exc:
        raise ContractError(str(exc)) from exc
    # An unsaved empty canvas is allowed, while persisted revisions retain a valid 0.2 DAG.
    tasks = dag(body["definition"])
    layout = body["layout"]
    if not isinstance(layout, dict) or layout.keys() - tasks.keys():
        raise HTTPException(422, "Layout must refer to tasks in the definition")
    for point in layout.values():
        if not isinstance(point, dict) or point.keys() != {"x", "y"} or any(
            type(value) not in (int, float) or not math.isfinite(value) or not -10000 <= value <= 10000
            for value in point.values()
        ):
            raise HTTPException(422, "Invalid layout coordinates")


def save(actor, body):
    checked_draft(body)
    identity = body["draft_id"]
    with session.db() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 721078062))", (identity,))
        current = connection.execute("SELECT * FROM studio.drafts WHERE id=%s", (identity,)).fetchone()
        if current and current["owner"] != actor.owner:
            raise HTTPException(404, "Draft unavailable")
        if body["revision"] != (current["current_revision"] if current else 0):
            raise HTTPException(409, "Draft revision changed. Load the latest version before saving.")
        revision = body["revision"] + 1
        if revision > 100:
            raise HTTPException(409, "Draft revision budget reached")
        if current:
            connection.execute("UPDATE studio.drafts SET current_revision=%s,title=%s,updated_at=now() WHERE id=%s",
                               (revision, body["title"], identity))
        else:
            connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 721078066))", (actor.owner,))
            if connection.execute("SELECT count(*) AS n FROM studio.drafts WHERE owner=%s", (actor.owner,)).fetchone()["n"] >= 40:
                raise HTTPException(429, "Draft storage quota reached")
            connection.execute("INSERT INTO studio.drafts (id,owner,current_revision,title) VALUES (%s,%s,%s,%s)",
                               (identity, actor.owner, revision, body["title"]))
        connection.execute("INSERT INTO studio.revisions (draft_id,revision,title,definition,layout) VALUES (%s,%s,%s,%s,%s)",
                           (identity, revision, body["title"], Jsonb(body["definition"]), Jsonb(body["layout"])))
        audit(connection, actor, "draft.saved", identity)
    return body | {"revision": revision}


def get(connection, actor, identity, revision=None):
    row = connection.execute("""
        SELECT d.id AS draft_id,r.revision,r.title,r.definition,r.layout,r.created_at
        FROM studio.drafts d JOIN studio.revisions r ON r.draft_id=d.id
        WHERE d.owner=%s AND d.id=%s AND r.revision=coalesce(%s,d.current_revision)
    """, (actor.owner, identity, revision)).fetchone()
    if not row:
        raise HTTPException(404, "Draft unavailable")
    return row


def execute(actor, identity, body, factory):
    if body.keys() != {"submission_id", "revision"} or type(body["revision"]) is not int:
        raise HTTPException(422, "Select a saved revision and a submission identifier")
    check("uuid", body["submission_id"])
    execution = uuid5(ID_NAMESPACE, f"{actor.owner}:{body['submission_id']}")
    with session.db() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 721078063))", (str(execution),))
        draft = get(connection, actor, identity, body["revision"])
        saved = connection.execute("SELECT * FROM studio.submissions WHERE id=%s", (execution,)).fetchone()
        if saved and (saved["draft_id"] != identity or saved["revision"] != body["revision"]):
            raise HTTPException(409, "Submission identifier conflict")
        if saved:
            document = saved["definition"]
        else:
            report = validate(actor, draft["definition"], factory)
            if not report["valid"]:
                raise HTTPException(422, report)
            correlation = uuid5(execution, "correlation")
            document = draft["definition"] | {"workflow_id": str(execution), "correlation_id": str(correlation),
                       "trace_context": {"traceparent": f"00-{correlation.hex}-{uuid5(execution,'trace').hex[:16]}-01"}}
            connection.execute("INSERT INTO studio.submissions (id,draft_id,revision,definition) VALUES (%s,%s,%s,%s)",
                               (execution, identity, body["revision"], Jsonb(document)))
            audit(connection, actor, "workflow.submission_requested", execution)
    return {"workflow_id": client(actor).submit(document)}
