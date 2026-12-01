"""The unprivileged proposer and bounded Runtime experiment coordinator."""

import asyncio
from datetime import timedelta
import logging

from nats.errors import Error as NATSError

import psycopg

from services.contracts import ContractError, check
from services.distributed.transport import STREAM, JetStreamTransport
from services.distributed.wire import decode, now
from ump.ai import ClientError
from . import model, observability, store

LOG = logging.getLogger("ump.adaptive")


def finish(connection, run, outcome, kind):
    connection.execute("UPDATE adaptive.runs SET outcome=%s WHERE id=%s", (outcome, run["id"]))
    if kind:
        store.audit(connection, run["owner"], kind, run["id"])


def experiment_state(connection, experiment, state):
    connection.execute("UPDATE adaptive.experiments SET state=%s WHERE id=%s", (state, experiment["id"]))
    store.audit(connection, experiment["owner"], f"experiment.{state.lower() if state != 'RUNNING' else 'started'}", experiment["id"])


def step(client):
    with store.db() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(721078051)")
        run = connection.execute("""
            SELECT r.* FROM adaptive.runs r
            WHERE r.outcome IN ('QUEUED','SUBMITTED') AND r.next_tick<=now() AND
                (r.experiment_id IS NULL OR NOT EXISTS (
                    SELECT 1 FROM adaptive.runs prior WHERE prior.experiment_id=r.experiment_id AND prior.position<r.position
                       AND prior.outcome IN ('QUEUED','SUBMITTED')
                ))
            ORDER BY r.next_tick,r.created_at,r.position LIMIT 1
        """).fetchone()
        if not run:
            return
        experiment = store.scoped(connection, "experiments", run["experiment_id"], run["owner"]) if run["experiment_id"] else None
        if experiment:
            store.lock(connection, experiment["id"])
            experiment = store.scoped(connection, "experiments", experiment["id"], experiment["owner"])
        expired = (experiment["deadline"] if experiment else run["created_at"] + timedelta(seconds=120)) <= now()
        if expired or (experiment and experiment["state"] == "CANCELLED"):
            try:
                client.cancel(str(run["id"]))
            except ClientError as exc:
                if exc.status not in {404, 503}:
                    raise
                if exc.status == 503 and not expired:
                    raise
            finish(connection, run, "CANCELLED" if experiment else "FAILED", None)
            if experiment and experiment["state"] not in store.TERMINAL and expired:
                store.audit(connection, run["owner"], "learning.budget_exhausted", experiment["id"])
                experiment_state(connection, experiment, "FAILED")
            return
        telemetry = connection.execute("SELECT * FROM adaptive.telemetry WHERE workflow_id=%s", (run["id"],)).fetchone()
        if telemetry:
            status = telemetry["status"]
            outcome = "COMPLETED" if status == "COMPLETED" else "FAILED"
            finish(connection, run, outcome, "experience.recorded")
            store.audit(connection, run["owner"], "performance.profile_updated", run["id"])
            if outcome == "FAILED" and run["kind"] == "active" and run["proposal_id"]:
                activated = store.active(connection, run["owner"])
                if activated and activated["proposal_id"] == run["proposal_id"]:
                    store.audit(connection, run["owner"], "regression.detected", run["id"])
            if experiment and not connection.execute("""
                SELECT 1 FROM adaptive.runs WHERE experiment_id=%s AND outcome IN ('QUEUED','SUBMITTED')
            """, (experiment["id"],)).fetchone():
                experiment_state(connection, experiment, "COMPLETED")
            return telemetry
        if run["outcome"] == "QUEUED":
            plan = run["definition"]["plan"]
            try:
                workflow, pins = model.definition(client, run["id"], run["dataset"], plan)
                if "bindings" in run["definition"] and run["definition"]["bindings"] != pins:
                    raise ContractError("A stored binding changed before submission")
                if client.submit(workflow) != str(run["id"]):
                    raise ContractError("Runtime returned an unexpected workflow identifier")
            except (ContractError, ClientError) as exc:
                if isinstance(exc, ClientError) and exc.status not in {400, 401, 403, 409, 422}:
                    raise
                finish(connection, run, "FAILED", "experience.recorded")
                if experiment and not connection.execute("""
                    SELECT 1 FROM adaptive.runs WHERE experiment_id=%s AND outcome IN ('QUEUED','SUBMITTED')
                """, (experiment["id"],)).fetchone():
                    experiment_state(connection, experiment, "COMPLETED")
                return
            connection.execute("UPDATE adaptive.runs SET outcome='SUBMITTED' WHERE id=%s", (run["id"],))
            if experiment and experiment["state"] == "QUEUED":
                experiment_state(connection, experiment, "RUNNING")
        connection.execute("UPDATE adaptive.runs SET next_tick=%s WHERE id=%s",
                           (now() + timedelta(seconds=0.4), run["id"]))


async def work():
    client = model.runtime_client()
    bus = JetStreamTransport("adaptive")
    # The Runtime and database remain authoritative after broker interruption.
    try:
        await bus.connect()
        await bus.subscribe(STREAM, "adaptive")
        while True:
            try:
                message = None
                if bus.connected:
                    try:
                        message = await bus.receive(timeout=0.4)
                    except NATSError:
                        LOG.warning("Adaptive wake-up delivery unavailable")
                else:
                    await asyncio.sleep(0.4)
                observation = await asyncio.to_thread(step, client)
                await asyncio.to_thread(observability.export, observation)
                if message:
                    try:
                        value = decode(message.data)
                        check("uuid", value["workflow_id"])
                        check("uuid", value["message_id"])
                    except (ValueError, KeyError, TypeError):
                        await message.reject()
                    else:
                        await message.ack()
            except (psycopg.OperationalError, ClientError, NATSError):
                LOG.warning("Adaptive coordinator waiting for UMP dependencies")
                await asyncio.sleep(1)
    finally:
        await bus.disconnect()
