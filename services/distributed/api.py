"""Authenticated workflow submission, inspection, cancellation and metrics."""

from datetime import timedelta

from fastapi import APIRouter, Depends, Header, HTTPException
from psycopg.types.json import Jsonb

from services.common import connect, json_bytes, read_document
from .auth import authenticate, principals
from .registry import resolve
from .wire import MAX_ACTIVE_WORKFLOWS, now
from .workflows import cancel_remaining, dag, finish_workflow, get_owned_workflow, lifecycle_event, read_tasks, task_event, validate_binding

router = APIRouter(prefix="/distributed")


def client(authorization: str = Header(default="")) -> str:
    return authenticate(authorization, principals())


@router.post("/workflows", status_code=202)
def submit(document: dict = Depends(read_document), owner: str = Depends(client)):
    tasks = dag(document)
    workflow_id = document["workflow_id"]
    definition = json_bytes(document)
    with connect("ump_runtime") as db:
        previous = db.execute("SELECT owner, definition FROM distributed.workflows WHERE id = %s", (workflow_id,)).fetchone()
        if previous:
            if previous["owner"] != owner or previous["definition"] != definition:
                raise HTTPException(409, "Conflicting workflow identifier")
            return {"workflow_id": workflow_id}
    bindings = {task_id: resolve(task, trace=document.get("trace_context")) for task_id, task in tasks.items()}
    for task_id, binding in bindings.items():
        if binding is not None:
            validate_binding(tasks[task_id], binding, bindings)
    with connect("ump_runtime") as db:
        db.execute("SELECT pg_advisory_xact_lock(721078021)")
        previous = db.execute("SELECT owner, definition FROM distributed.workflows WHERE id = %s", (workflow_id,)).fetchone()
        if previous:
            if previous["owner"] != owner or previous["definition"] != definition:
                raise HTTPException(409, "Conflicting workflow identifier")
            return {"workflow_id": workflow_id}
        recent = db.execute("""
            SELECT count(*) AS total FROM distributed.workflows
            WHERE owner = %s AND created_at > now() - interval '1 minute'
        """, (owner,)).fetchone()["total"]
        if recent >= 30:
            raise HTTPException(429, "Workflow submission rate exceeded")
        active = db.execute("SELECT count(*) AS total FROM distributed.workflows WHERE status = 'RUNNING'").fetchone()["total"]
        if active >= MAX_ACTIVE_WORKFLOWS:
            raise HTTPException(429, "Active workflow quota exceeded")
        workflow = db.execute("""
            INSERT INTO distributed.workflows (id, owner, definition, correlation_id, trace_context, status, deadline)
            VALUES (%s, %s, %s, %s, %s, 'RUNNING', %s) RETURNING *
        """, (workflow_id, owner, definition, document["correlation_id"], Jsonb(document.get("trace_context")),
              now() + timedelta(seconds=document["timeout_seconds"]))).fetchone()
        lifecycle_event(db, workflow, "workflow.created")
        lifecycle_event(db, workflow, "workflow.started")
        for task_id, task in tasks.items():
            row = db.execute("""
                INSERT INTO distributed.tasks (workflow_id, id, spec, state, binding)
                VALUES (%s, %s, %s, 'PENDING', %s) RETURNING *
            """, (workflow_id, task_id, Jsonb(task), Jsonb(bindings[task_id]) if bindings[task_id] else None)).fetchone()
            task_event(db, workflow, row, "task.requested")
        for task_id, task in tasks.items():
            with db.cursor() as cursor:
                cursor.executemany("INSERT INTO distributed.dependencies VALUES (%s, %s, %s, %s)", [
                    (workflow_id, task_id, slot, parent) for slot, parent in task["dependencies"].items()
                ])
    return {"workflow_id": workflow_id}


@router.get("/workflows/{workflow_id}")
def workflow_status(workflow_id: str, owner: str = Depends(client)):
    with connect("ump_runtime") as db:
        workflow = get_owned_workflow(db, workflow_id, owner)
        tasks = read_tasks(db, workflow_id)
        attempts = db.execute("""
            SELECT id, task_id, number, started_at, finished_at, deadline, status
            FROM distributed.attempts WHERE workflow_id = %s ORDER BY task_id, number
        """, (workflow_id,)).fetchall()
    return {"workflow_id": workflow_id, "status": workflow["status"], "correlation_id": workflow["correlation_id"],
            "tasks": {key: {k: task[k] for k in ("state", "attempt", "execution_id", "binding", "artifact", "error")}
                      for key, task in tasks.items()}, "attempts": attempts}


@router.post("/workflows/{workflow_id}/cancel")
def cancel(workflow_id: str, owner: str = Depends(client)):
    with connect("ump_runtime") as db:
        workflow = get_owned_workflow(db, workflow_id, owner, lock=True)
        if workflow["status"] == "RUNNING":
            cancel_remaining(db, workflow, read_tasks(db, workflow_id).values())
            finish_workflow(db, workflow, "CANCELLED")
            return {"status": "CANCELLED"}
        return {"status": workflow["status"]}


@router.get("/metrics")
def metrics(owner: str = Depends(client)):
    with connect("ump_runtime") as db:
        workflow_summary = db.execute("""
            SELECT count(*) FILTER (WHERE status = 'RUNNING') AS active_workflows,
            coalesce(avg(extract(epoch FROM finished_at - created_at)), 0) AS mean_workflow_seconds
            FROM distributed.workflows WHERE owner = %s
        """, (owner,)).fetchone()
        counts = db.execute("""
            SELECT t.state, count(*) AS total, sum(greatest(t.attempt - 1, 0)) AS retries,
                   sum(coalesce((t.artifact->>'size_bytes')::int, 0)) AS artifact_bytes
            FROM distributed.tasks t JOIN distributed.workflows w ON w.id = t.workflow_id
            WHERE w.owner = %s GROUP BY t.state
        """, (owner,)).fetchall()
        broker = db.execute("""
            SELECT (SELECT count(*) FROM distributed.outbox WHERE sent_at IS NULL) AS pending_messages,
                   (SELECT coalesce(sum(duplicates), 0) FROM distributed.inbox) AS duplicate_messages
        """).fetchone()
    return {**workflow_summary, **broker, "tasks": counts}
