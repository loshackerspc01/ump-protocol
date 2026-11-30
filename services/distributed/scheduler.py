"""Recoverable planning and authenticated result processing."""

import asyncio
from datetime import timedelta
import logging
from pathlib import Path
from random import uniform
from uuid import uuid4

from fastapi import HTTPException
from nats.errors import Error as NATSError
import psycopg
from psycopg.types.json import Jsonb

from services.common import connect
from services.contracts import ContractError, check, check_contract
from .auth import artifacts
from .registry import resolve
from .transport import STREAM, JetStreamTransport
from .wire import MAX_ACTIVE_ATTEMPTS, decode, digest, enqueue, envelope, now, structured_error
from .workflows import (
    ACTIVE, INCOMPATIBLE, TERMINAL, cancel_remaining, capability_event, finish_attempt, finish_workflow,
    read_tasks, schedule_attempt, task_event, transition, validate_binding,
)

log = logging.getLogger(__name__)
TIMEOUT = structured_error("task-timeout", "Attempt exceeded its deadline", retryable=True)
CORRUPT = structured_error("invalid-artifact", "Outcome artifact failed integrity or schema validation")
RECEIVED = {"task.started", "task.progress", "task.completed", "task.failed"}


def fail_attempt(db, workflow, task, error, *, timed_out=False, cause=None):
    finish_attempt(db, task, "TIMED_OUT" if timed_out else "FAILED")
    if timed_out:
        transition(db, task, "TIMED_OUT", error=error)
        task_event(db, workflow, task, "task.timed_out", error=error)
    if error["retryable"] and task["attempt"] < task["spec"]["max_attempts"]:
        delay = 0.4 * 2 ** (task["attempt"] - 1)
        transition(db, task, "RETRY_SCHEDULED", error=error, retry_at=now() + timedelta(seconds=uniform(delay / 2, delay)))
        task_event(db, workflow, task, "task.retry_scheduled", cause=cause)
    elif error["retryable"]:
        transition(db, task, "DEAD_LETTERED", error=error)
        task_event(db, workflow, task, "task.dead_lettered", cause=cause, dead=True, error=error)
    else:
        transition(db, task, "FAILED", error=error)
        task_event(db, workflow, task, "task.failed", cause=cause, error=error)


def binding_available(db, binding):
    digest = (binding or {}).get("image_digest")
    if digest is None:
        return True
    db.execute("SELECT pg_advisory_xact_lock_shared(hashtextextended(%s, 721078032))", (digest,))
    return db.execute("""
        SELECT 1 FROM factory.active_bindings WHERE service_id=%s AND version=%s AND image_digest=%s
    """, (binding["service_id"], binding["service_version"], digest)).fetchone() is not None


def reject_revoked(db, workflow, task):
    error = structured_error("service-revoked", "The pinned deployment is no longer authorized")
    finish_attempt(db, task, "CANCELLED")
    transition(db, task, "FAILED", error=error)
    task_event(db, workflow, task, "task.failed", error=error)


def plan(db, workflow, task, tasks, capacity):
    if task["state"] in TERMINAL:
        return 0
    if not binding_available(db, task["binding"]):
        was_active = task["state"] in ACTIVE
        reject_revoked(db, workflow, task)
        return -int(was_active)
    if task["state"] in ACTIVE:
        attempt = db.execute("SELECT deadline FROM distributed.attempts WHERE id = %s", (task["execution_id"],)).fetchone()
        if attempt["deadline"] <= now():
            fail_attempt(db, workflow, task, TIMEOUT, timed_out=True)
            return -1
        return 0
    if task["state"] == "RETRY_SCHEDULED" and task["retry_at"] > now():
        return 0
    deps = task["spec"]["dependencies"]
    if any(tasks[dependency]["state"] != "COMPLETED" for dependency in deps.values()):
        if task["state"] == "PENDING":
            transition(db, task, "WAITING_DEPENDENCIES")
        return 0

    if task["binding"] is None:
        if task["state"] != "WAITING_CAPABILITY":
            transition(db, task, "WAITING_CAPABILITY")
            capability_event(db, workflow, task, "capability.requested")
        return 0

    try:
        validate_binding(task["spec"], task["binding"], {key: row["binding"] for key, row in tasks.items()})
    except ContractError:
        transition(db, task, "FAILED", error=INCOMPATIBLE)
        task_event(db, workflow, task, "task.failed", error=INCOMPATIBLE)
        return 0

    if task["state"] != "READY":
        transition(db, task, "READY")
    if capacity <= 0:
        return 0
    refs = {slot: tasks[parent]["artifact"] for slot, parent in deps.items()}
    return int(schedule_attempt(db, workflow, task, refs))


def settle_workflow(db, workflow, tasks):
    if any(task["state"] in {"FAILED", "DEAD_LETTERED"} for task in tasks.values()):
        cancel_remaining(db, workflow, tasks.values())
        finish_workflow(db, workflow, "FAILED")
    elif all(task["state"] == "COMPLETED" for task in tasks.values()):
        finish_workflow(db, workflow, "COMPLETED")


def tick() -> bool:
    with connect("ump_runtime") as db:
        if not db.execute("SELECT pg_try_advisory_xact_lock(721078022) AS locked").fetchone()["locked"]:
            return False
        workflow = db.execute("""
            SELECT * FROM distributed.workflows WHERE status = 'RUNNING' AND next_scan <= now()
            ORDER BY next_scan LIMIT 1 FOR UPDATE SKIP LOCKED
        """).fetchone()
        if workflow is None:
            return False
        tasks = read_tasks(db, workflow["id"])
        if workflow["deadline"] <= now():
            for task in tasks.values():
                if task["state"] in ACTIVE:
                    fail_attempt(db, workflow, task, TIMEOUT | {"retryable": False}, timed_out=False)
            cancel_remaining(db, workflow, tasks.values())
            finish_workflow(db, workflow, "FAILED")
            return True
        active = db.execute("SELECT count(*) AS total FROM distributed.tasks WHERE state = ANY(%s)", (list(ACTIVE),)).fetchone()["total"]
        capacity = MAX_ACTIVE_ATTEMPTS - active
        # Retrying a missing capability is bounded by the workflow deadline.
        for task in tasks.values():
            if task["state"] in {"FAILED", "DEAD_LETTERED"}:
                break
            capacity -= plan(db, workflow, task, tasks, capacity)
            if task["state"] in {"FAILED", "DEAD_LETTERED"}:
                break
        settle_workflow(db, workflow, tasks)
        db.execute("UPDATE distributed.workflows SET next_scan = now() + interval '300 milliseconds' WHERE id = %s", (workflow["id"],))
        return True


def reconcile_capabilities():
    # Network discovery stays outside the scheduler locks. A Registry outage
    # cannot stop already-pinned tasks in this or another workflow.
    with connect("ump_runtime") as db:
        waiting = db.execute("""
            SELECT t.workflow_id, t.id, t.spec, w.trace_context
            FROM distributed.tasks t JOIN distributed.workflows w ON w.id = t.workflow_id
            WHERE t.state = 'WAITING_CAPABILITY' AND w.status = 'RUNNING' AND w.deadline > now()
            ORDER BY w.created_at, t.id
        """).fetchall()
    resolved = {}
    for entry in waiting:
        spec = entry["spec"]
        key = tuple(spec.get(field) for field in ("capability", "target_service", "service_version"))
        if key not in resolved:
            try:
                resolved[key] = resolve(spec, trace=entry["trace_context"])
            except HTTPException:
                return
        binding = resolved[key]
        if binding is None:
            continue
        with connect("ump_runtime") as db:
            workflow = db.execute("""
                SELECT * FROM distributed.workflows WHERE id = %s AND status = 'RUNNING' AND deadline > now()
                FOR UPDATE
            """, (entry["workflow_id"],)).fetchone()
            if workflow is None:
                continue
            tasks = read_tasks(db, workflow["id"])
            task = tasks[entry["id"]]
            if task["state"] != "WAITING_CAPABILITY" or task["binding"] is not None:
                continue
            try:
                validate_binding(spec, binding, {key: row["binding"] for key, row in tasks.items()})
            except ContractError:
                transition(db, task, "FAILED", error=INCOMPATIBLE)
                task_event(db, workflow, task, "task.failed", error=INCOMPATIBLE)
                settle_workflow(db, workflow, tasks)
            else:
                db.execute("UPDATE distributed.tasks SET binding = %s WHERE workflow_id = %s AND id = %s",
                           (Jsonb(binding), workflow["id"], task["id"]))
                capability_event(db, workflow, task, "capability.available")
                db.execute("UPDATE distributed.workflows SET next_scan = now() WHERE id = %s", (workflow["id"],))


async def capability_loop():
    while True:
        try:
            await asyncio.to_thread(reconcile_capabilities)
        except psycopg.OperationalError:
            log.warning("Capability reconciliation waiting for database")
        await asyncio.sleep(0.5)


def quarantine(db, subject, receipt, reason):
    fresh = db.execute("""
        INSERT INTO distributed.quarantine (subject, receipt_hash, reason)
        VALUES (%s, %s, %s) ON CONFLICT DO NOTHING
    """, (subject, receipt, reason)).rowcount
    if fresh:
        event = envelope("message.quarantined", "runtime", uuid4(), payload={"reason": reason, "digest": receipt})
        enqueue(db, "ump.dead.message", "quarantine-event", event)


def verify_artifact(workflow, task, ref):
    binding = task["binding"]
    if (ref["artifact_id"], ref["execution_id"], ref["workflow_id"], ref["task_id"], ref["source_service"],
        ref["output_schema"], ref["ownership"]) != (
        str(task["execution_id"]), str(task["execution_id"]), str(workflow["id"]), task["id"],
        binding["service_id"], binding["output_schema"], workflow["owner"],
    ):
        return False
    code, metadata = artifacts(f"/objects/{ref['artifact_id']}", trace=workflow["trace_context"])
    if code >= 500:
        raise OSError("Artifact Store unavailable")
    if code != 200 or decode(metadata) != ref:
        return False
    code, data = artifacts(f"/objects/{ref['artifact_id']}/data", trace=workflow["trace_context"])
    if code >= 500:
        raise OSError("Artifact Store unavailable")
    if code != 200 or len(data) != ref["size_bytes"] or digest(data) != ref["checksum_sha256"]:
        return False
    try:
        check_contract(binding["output_schema"], decode(data, maximum=262_144))
    except (ValueError, RecursionError):
        return False
    return True


def apply(db, workflow, task, attempt, event):
    name = event["message_type"]
    cause = event["message_id"]
    if name == "task.started":
        if task["state"] != "DISPATCHED":
            return "out-of-order"
        transition(db, task, "RUNNING")
        db.execute("UPDATE distributed.attempts SET started_at = %s, status = 'RUNNING' WHERE id = %s", (event["timestamp"], attempt["id"]))
        task_event(db, workflow, task, name, cause=cause)
    elif name == "task.progress":
        if task["state"] != "RUNNING":
            return "out-of-order"
        task_event(db, workflow, task, name, cause=cause)
    elif name == "task.failed":
        fail_attempt(db, workflow, task, event["error"], cause=cause)
    else:
        transition(db, task, "VALIDATING")
        ref = event["artifact_references"][0]
        verified = verify_artifact(workflow, task, ref)
        if attempt["deadline"] <= now():
            fail_attempt(db, workflow, task, TIMEOUT, timed_out=True, cause=cause)
        elif not verified:
            fail_attempt(db, workflow, task, CORRUPT, cause=cause)
        else:
            finish_attempt(db, task, "COMPLETED")
            transition(db, task, "COMPLETED", artifact=ref)
            task_event(db, workflow, task, name, cause=cause, artifact_references=[ref])
            verified = envelope("artifact.validated", "runtime", workflow["correlation_id"], cause=cause,
                                trace=workflow["trace_context"], workflow_id=str(workflow["id"]),
                                task_id=task["id"], execution_id=str(attempt["id"]), artifact_references=[ref])
            enqueue(db, "ump.event.artifact.validated", "artifact-event", verified)
    log.info("task_event=%s workflow_id=%s task_id=%s execution_id=%s correlation_id=%s service=%s version=%s attempt=%s state=%s artifact_id=%s error_code=%s",
             name, workflow["id"], task["id"], attempt["id"], workflow["correlation_id"], event["source_service"],
             event["service_version"], event["attempt"], task["state"], (task["artifact"] or {}).get("artifact_id"),
             (task["error"] or {}).get("code"))
    return "applied"


def receive(subject: str, data: bytes) -> bool:
    receipt = digest(data)
    with connect("ump_runtime") as db:
        try:
            event = decode(data)
            check("task-event", event)
            if event["message_type"] not in RECEIVED or subject != f"ump.result.{event['source_service']}":
                raise ContractError("Event does not match result subject")
        except (ValueError, RecursionError):
            quarantine(db, subject, receipt, "invalid-envelope")
            return False

        # A single database transaction covers inbox deduplication and state mutation.
        claim = db.execute("""
            INSERT INTO distributed.inbox (subject, message_id, receipt_hash, outcome)
            VALUES (%s, %s, %s, 'received') ON CONFLICT DO NOTHING
        """, (subject, event["message_id"], receipt)).rowcount
        if not claim:
            previous = db.execute("""
                UPDATE distributed.inbox SET duplicates = duplicates + 1 WHERE subject = %s AND message_id = %s
                RETURNING receipt_hash
            """, (subject, event["message_id"])).fetchone()
            if previous["receipt_hash"] != receipt:
                quarantine(db, subject, receipt, "message-id-conflict")
            return True
        workflow = db.execute("SELECT * FROM distributed.workflows WHERE id = %s FOR UPDATE", (event["workflow_id"],)).fetchone()
        outcome = "stale"
        if workflow and workflow["status"] == "RUNNING":
            task = db.execute("SELECT * FROM distributed.tasks WHERE workflow_id = %s AND id = %s",
                              (workflow["id"], event["task_id"])).fetchone()
            if task and task["state"] in ACTIVE and str(task["execution_id"]) == event["execution_id"]:
                attempt = db.execute("SELECT * FROM distributed.attempts WHERE id = %s", (task["execution_id"],)).fetchone()
                expected = (task["binding"]["service_id"], task["binding"]["service_version"], task["attempt"],
                            str(workflow["correlation_id"]), str(attempt["command_id"]), str(attempt["id"]))
                actual = (event["source_service"], event["service_version"], event["attempt"],
                          event["correlation_id"], event.get("causation_id"), event["idempotency_key"])
                if actual != expected or event["target_service"] != expected[0] or event.get("trace_context") != workflow["trace_context"]:
                    quarantine(db, subject, receipt, "binding-mismatch")
                    outcome = "rejected"
                elif attempt["deadline"] > now() and workflow["deadline"] > now():
                    if not binding_available(db, task["binding"]):
                        reject_revoked(db, workflow, task)
                        outcome = "revoked"
                    else:
                        outcome = apply(db, workflow, task, attempt, event)
                    current = read_tasks(db, workflow["id"])
                    settle_workflow(db, workflow, current)
                    db.execute("UPDATE distributed.workflows SET next_scan = now() WHERE id = %s", (workflow["id"],))
        db.execute("UPDATE distributed.inbox SET outcome = %s WHERE subject = %s AND message_id = %s",
                   (outcome, subject, event["message_id"]))
        return outcome != "rejected"


async def planning_loop(transport):
    while True:
        try:
            found = await asyncio.to_thread(tick)
            if transport.connected:
                Path("/tmp/orchestrator-ready").touch()
        except psycopg.OperationalError:
            log.warning("Planner waiting for database")
            found = False
        if not found:
            await asyncio.sleep(0.15)


async def consume(transport):
    while True:
        if not transport.connected:
            await asyncio.sleep(0.2)
            continue
        try:
            delivery = await transport.receive()
            if delivery is None:
                continue
            try:
                accepted = await asyncio.to_thread(receive, delivery.subject, delivery.data)
            except (OSError, psycopg.OperationalError):
                await delivery.retry(delay=0.75)
            else:
                if accepted:
                    await delivery.ack()
                else:
                    await delivery.reject()
        except NATSError:
            log.warning("Result consumer waiting for connection")
            await asyncio.sleep(0.3)


async def run():
    transport = JetStreamTransport("runtime")
    await transport.connect()
    try:
        await transport.subscribe(STREAM, "runtime")
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(planning_loop(transport))
            tasks.create_task(consume(transport))
            tasks.create_task(capability_loop())
    finally:
        await transport.disconnect()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())
