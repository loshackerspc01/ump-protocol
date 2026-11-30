"""DAG validation and persistent workflow transitions."""

from datetime import timedelta
from graphlib import CycleError, TopologicalSorter
from uuid import uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from services.common import MAX_DOCUMENT_BYTES, json_bytes
from services.contracts import ContractError, check, check_contract
from .wire import MAX_INLINE_BYTES, enqueue, envelope, now, stamp, structured_error, task_subject, validate_text

TERMINAL = frozenset({"COMPLETED", "FAILED", "CANCELLED", "DEAD_LETTERED"})
ACTIVE = frozenset({"DISPATCHED", "RUNNING", "VALIDATING"})
TRANSITIONS = {
    "PENDING": {"WAITING_DEPENDENCIES", "WAITING_CAPABILITY", "READY", "FAILED", "CANCELLED"},
    "WAITING_DEPENDENCIES": {"WAITING_CAPABILITY", "READY", "FAILED", "CANCELLED"},
    "WAITING_CAPABILITY": {"READY", "FAILED", "CANCELLED"},
    "READY": {"DISPATCHED", "FAILED", "CANCELLED"},
    "DISPATCHED": {"RUNNING", "VALIDATING", "FAILED", "TIMED_OUT", "RETRY_SCHEDULED", "DEAD_LETTERED", "CANCELLED"},
    "RUNNING": {"VALIDATING", "FAILED", "TIMED_OUT", "RETRY_SCHEDULED", "DEAD_LETTERED", "CANCELLED"},
    "VALIDATING": {"COMPLETED", "FAILED", "TIMED_OUT", "RETRY_SCHEDULED", "DEAD_LETTERED", "CANCELLED"},
    "RETRY_SCHEDULED": {"READY", "FAILED", "CANCELLED"},
    "TIMED_OUT": {"RETRY_SCHEDULED", "DEAD_LETTERED", "FAILED", "CANCELLED"},
}


def dag(document: dict) -> dict[str, dict]:
    check("workflow-definition", document)
    try:
        validate_text(document)
    except ValueError as exc:
        raise ContractError(str(exc)) from exc
    tasks = {task["task_id"]: task for task in document["tasks"]}
    if any(len(json_bytes(task["payload"])) > MAX_INLINE_BYTES for task in tasks.values()):
        raise ContractError("Task inline payload exceeds 32768 bytes")
    if len(tasks) != len(document["tasks"]):
        raise ContractError("Duplicate task ID")
    edges = {task_id: set(task["dependencies"].values()) for task_id, task in tasks.items()}
    if any(refs - tasks.keys() for refs in edges.values()):
        raise ContractError("Unknown dependency")
    if any(("target_service" in task) != ("service_version" in task) for task in tasks.values()):
        raise ContractError("Supply both service identity and version when pinning")
    try:
        order = tuple(TopologicalSorter(edges).static_order())
    except CycleError as exc:
        raise ContractError("Workflow contains a dependency cycle") from exc
    return {task_id: tasks[task_id] for task_id in order}


def validate_binding(task: dict, binding: dict, sources: dict) -> None:
    check_contract(binding["input_schema"], task["payload"])
    if set(binding["dependencies"]) != task["dependencies"].keys():
        raise ContractError("Incompatible dependency slots")
    for slot, parent_id in task["dependencies"].items():
        parent = sources[parent_id]
        if parent is not None and parent["output_schema"] != binding["dependencies"][slot]:
            raise ContractError("Incompatible dependency output schema")


def context(workflow: dict) -> dict:
    return {"trace": workflow["trace_context"], "workflow_id": str(workflow["id"])}


def lifecycle_event(db, workflow: dict, name: str, **fields) -> None:
    event = envelope(name, "runtime", workflow["correlation_id"], **context(workflow), **fields)
    enqueue(db, f"ump.event.{name}", "workflow-event", event)


def capability_event(db, workflow: dict, task: dict, name: str) -> None:
    event = envelope(name, "runtime", workflow["correlation_id"], **context(workflow),
                     task_id=task["id"], capability=task["spec"]["capability"])
    enqueue(db, f"ump.event.{name}", "capability-request", event)


def task_event(db, workflow: dict, task: dict, name: str, *, cause=None, dead=False, **fields) -> None:
    if task["execution_id"] is not None:
        fields |= {"execution_id": str(task["execution_id"]), "attempt": task["attempt"],
                   "idempotency_key": str(task["execution_id"]), "target_service": task["binding"]["service_id"],
                   "service_version": task["binding"]["service_version"]}
    event = envelope(name, "runtime", workflow["correlation_id"], **context(workflow), task_id=task["id"],
                     cause=cause, **fields)
    enqueue(db, f"ump.dead.{name}" if dead else f"ump.event.{name}", "task-event", event)


def transition(db, task: dict, state: str, *, error=None, artifact=None, retry_at=None) -> None:
    if state not in TRANSITIONS.get(task["state"], ()):
        raise RuntimeError(f"Invalid transition from {task['state']} to {state}")
    db.execute("""
        UPDATE distributed.tasks SET state = %s, error = %s, artifact = %s, retry_at = %s
        WHERE workflow_id = %s AND id = %s
    """, (state, Jsonb(error) if error else None, Jsonb(artifact) if artifact else None,
          retry_at, task["workflow_id"], task["id"]))
    task.update(state=state, error=error, artifact=artifact, retry_at=retry_at)


def schedule_attempt(db, workflow: dict, task: dict, refs: dict) -> bool:
    binding = task["binding"]
    execution_id = str(uuid4())
    attempt = task["attempt"] + 1
    timeout = task["spec"]["timeout_seconds"]
    if "timeout_seconds" in binding:
        timeout = min(timeout, binding["timeout_seconds"])
    deadline = min(workflow["deadline"], now() + timedelta(seconds=timeout))
    command = envelope("task.requested", "runtime", workflow["correlation_id"], **context(workflow),
                       task_id=task["id"], execution_id=execution_id, idempotency_key=execution_id,
                       attempt=attempt, target_service=binding["service_id"], service_version=binding["service_version"],
                       deadline=stamp(deadline), payload=task["spec"]["payload"], artifact_references=refs)
    if len(json_bytes(command)) > MAX_DOCUMENT_BYTES:
        error = structured_error("command-too-large", "Task and artifact references exceed the broker message limit")
        transition(db, task, "FAILED", error=error)
        task_event(db, workflow, task, "task.failed", error=error)
        return False
    db.execute("""
        INSERT INTO distributed.attempts (id, workflow_id, task_id, number, command_id, deadline, status)
        VALUES (%s, %s, %s, %s, %s, %s, 'DISPATCHED')
    """, (execution_id, workflow["id"], task["id"], attempt, command["message_id"], deadline))
    db.execute("""
        INSERT INTO artifact.grants (execution_id, workflow_id, task_id, owner, worker, output_schema, inputs,
                                     correlation_id, command_id, trace_context, expires_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (execution_id, workflow["id"], task["id"], workflow["owner"], binding["service_id"],
          binding["output_schema"], Jsonb(refs), workflow["correlation_id"], command["message_id"],
          Jsonb(workflow["trace_context"]), deadline))
    db.execute("""
        UPDATE distributed.tasks SET execution_id = %s, attempt = %s WHERE workflow_id = %s AND id = %s
    """, (execution_id, attempt, workflow["id"], task["id"]))
    task.update(execution_id=execution_id, attempt=attempt)
    transition(db, task, "DISPATCHED")
    enqueue(db, task_subject(binding["service_id"], binding["service_version"]), "task-command", command)
    task_event(db, workflow, task, "task.dispatched", cause=command["message_id"])
    return True


def finish_attempt(db, task: dict, state: str) -> None:
    execution_id = task["execution_id"]
    if execution_id is not None:
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 721078023))", (str(execution_id),))
        db.execute("UPDATE artifact.grants SET active = false WHERE execution_id = %s", (execution_id,))
        db.execute("""
            UPDATE distributed.attempts SET status = %s, finished_at = now()
            WHERE id = %s AND finished_at IS NULL
        """, (state, execution_id))


def finish_workflow(db, workflow: dict, state: str) -> None:
    db.execute("UPDATE distributed.workflows SET status = %s, finished_at = now() WHERE id = %s", (state, workflow["id"]))
    lifecycle_event(db, workflow, "workflow." + state.lower())


def cancel_remaining(db, workflow: dict, tasks) -> None:
    for task in tasks:
        if task["state"] not in TERMINAL:
            if task["state"] == "WAITING_CAPABILITY":
                capability_event(db, workflow, task, "capability.unavailable")
            finish_attempt(db, task, "CANCELLED")
            transition(db, task, "CANCELLED")
            task_event(db, workflow, task, "task.cancelled")


def get_owned_workflow(db, workflow_id: str, owner: str, *, lock=False) -> dict:
    check("uuid", workflow_id)
    query = "SELECT * FROM distributed.workflows WHERE id = %s AND owner = %s"
    row = db.execute(query + (" FOR UPDATE" if lock else ""), (workflow_id, owner)).fetchone()
    if row is None:
        raise HTTPException(404, "Workflow unavailable")
    return row


def read_tasks(db, workflow_id) -> dict:
    rows = db.execute("SELECT * FROM distributed.tasks WHERE workflow_id = %s ORDER BY id", (workflow_id,)).fetchall()
    return {row["id"]: row for row in rows}


INCOMPATIBLE = structured_error("contract-incompatible", "Task input and dependency schemas do not match")
