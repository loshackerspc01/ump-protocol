"""Receive a pinned task, validate its inputs, and publish an authenticated outcome."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime
import logging
from threading import Lock
from time import monotonic
from uuid import uuid4

from fastapi import Depends, Header, HTTPException
from nats.errors import Error as NATSError

from services.common import api, json_bytes, read_document, secret
from services.contracts import ContractError, check, check_contract
from services.distributed.auth import artifacts, authenticate
from services.distributed.transport import STREAM, JetStreamTransport
from services.distributed.wire import MAX_ARTIFACT_BYTES, decode, digest, envelope, now, stable_id, structured_error, task_subject, validate_text
from ump.distributed import Retryable

log = logging.getLogger(__name__)


class ExpiredExecution(ValueError):
    """The Runtime revoked or timed out a command."""


def receive_inputs(command, manifest):
    references = command["artifact_references"]
    if references.keys() != manifest["dependencies"].keys():
        raise ContractError("Invalid dependency slots")
    values = {}
    for slot, ref in references.items():
        uri = manifest["dependencies"][slot]
        if uri != ref["output_schema"] or ref["workflow_id"] != command["workflow_id"]:
            raise ContractError("Invalid artifact binding")
        status, data = artifacts(f"/objects/{ref['artifact_id']}/data", attempt=command["execution_id"],
                                 trace=command.get("trace_context"))
        if status >= 500:
            raise OSError("Dependency store unavailable")
        if status == 403:
            raise ExpiredExecution()
        if status != 200 or len(data) != ref["size_bytes"] or digest(data) != ref["checksum_sha256"]:
            raise ContractError("Invalid dependency data")
        value = decode(data, maximum=MAX_ARTIFACT_BYTES)
        check_contract(uri, value)
        values[slot] = value
    return values


class Worker:
    def __init__(self, manifest, handler):
        check("distributed-manifest", manifest)
        self.manifest = manifest
        self.handler = handler
        self.name = manifest["service_id"]
        self.version = manifest["service_version"]
        self.transport = JetStreamTransport(self.name)
        self.ready = False

    async def publish(self, subject, schema, document):
        check(schema, document)
        await self.transport.publish(subject, json_bytes(document), message_id=document["message_id"])

    async def emit(self, command, kind, **fields):
        keys = ("workflow_id", "task_id", "execution_id", "attempt", "idempotency_key", "target_service", "service_version")
        document = envelope(kind, self.name, command["correlation_id"], trace=command.get("trace_context"),
                            message_id=stable_id(command["execution_id"], kind), cause=command["message_id"],
                            **{key: command[key] for key in keys}, **fields)
        await self.publish(f"ump.result.{self.name}", "task-event", document)

    def validate_command(self, subject, raw):
        command = decode(raw)
        check("task-command", command)
        if subject != task_subject(self.name, self.version) or (
            command["source_service"], command["target_service"], command["service_version"]
        ) != ("runtime", self.name, self.version) or command["idempotency_key"] != command["execution_id"]:
            raise ContractError("Command identity does not match subscribed binding")
        if datetime.fromisoformat(command["deadline"]) <= now():
            raise ExpiredExecution()
        return command

    def grant(self, command):
        status, data = artifacts(f"/grants/{command['execution_id']}", trace=command.get("trace_context"))
        if status >= 500:
            raise OSError("Grant service unavailable")
        if status == 403:
            raise ExpiredExecution()
        if status != 200:
            raise ContractError("Grant lookup rejected")
        grant = decode(data)
        keys = ("workflow_id", "task_id", "message_id", "correlation_id", "trace_context", "artifact_references")
        if any(grant[key] != command.get(key) for key in keys):
            raise ContractError("Command fields disagree with authorized grant")
        return grant["artifact"]

    def execute(self, command, dependencies):
        return self.handler(command["payload"], dependencies, command["attempt"])

    async def process(self, command):
        started = monotonic()
        try:
            previous = await asyncio.to_thread(self.grant, command)
            if previous is not None:
                await self.emit(command, "task.completed", artifact_references=[previous])
                return
            await self.emit(command, "task.started")
            check_contract(self.manifest["input_schema"], command["payload"])
            dependencies = await asyncio.to_thread(receive_inputs, command, self.manifest)
            await self.emit(command, "task.progress", payload={"stage": "inputs-validated"})
            try:
                result = await asyncio.to_thread(self.execute, command, dependencies)
            except Retryable:
                raise
            except Exception:
                log.warning("Capability handler failed")
                await self.emit(command, "task.failed", error=structured_error("handler-error", "Handler failed"))
                return
            check_contract(self.manifest["output_schema"], result)
            status, data = await asyncio.to_thread(
                artifacts, f"/objects/{command['execution_id']}", method="POST", body=result,
                trace=command.get("trace_context"),
            )
            if status >= 500:
                raise OSError("Output store unavailable")
            if status == 403:
                raise ExpiredExecution()
            if status != 200:
                raise ContractError("Artifact Store rejected output")
            artifact = decode(data)
            check("artifact-reference", artifact)
        except Retryable:
            await self.emit(command, "task.failed", error=structured_error("handler-retry", "Transient handler failure", True))
        except ContractError:
            await self.emit(command, "task.failed", error=structured_error("invalid-data", "Input or output failed validation"))
        else:
            await self.emit(command, "task.completed", artifact_references=[artifact])
        log.info("workflow_id=%s task_id=%s execution_id=%s correlation_id=%s service_id=%s version=%s attempt=%s duration_ms=%d",
                 command["workflow_id"], command["task_id"], command["execution_id"], command["correlation_id"],
                 self.name, self.version, command["attempt"], (monotonic() - started) * 1000)

    async def run(self):
        try:
            while not self.ready:
                try:
                    await self.transport.connect()
                    await self.transport.subscribe(STREAM, self.name)
                    await self.publish(f"ump.health.{self.name}", "service-health-event",
                                       envelope("service.healthy", self.name, uuid4(),
                                                target_service=self.name, service_version=self.version))
                    self.ready = True
                except NATSError:
                    log.warning("Worker waiting for its durable broker binding")
                    await self.transport.disconnect()
                    await asyncio.sleep(0.5)
            while True:
                if not self.transport.connected:
                    await asyncio.sleep(0.2)
                    continue
                try:
                    delivery = await self.transport.receive()
                    if delivery is None:
                        continue
                    try:
                        command = self.validate_command(delivery.subject, delivery.data)
                    except ExpiredExecution:
                        await delivery.ack()
                        continue
                    except (ValueError, RecursionError):
                        log.warning("Rejected invalid task command")
                        event = envelope("message.quarantined", self.name, uuid4(),
                                         payload={"reason": "invalid-command", "digest": digest(delivery.data)})
                        await self.publish(f"ump.dead.worker.{self.name}", "quarantine-event", event)
                        await delivery.reject()
                        continue
                    try:
                        await self.process(command)
                    except ExpiredExecution:
                        pass
                    except OSError:
                        await delivery.retry(delay=0.75)
                        continue
                    await delivery.ack()
                except NATSError:
                    log.warning("Worker waiting for broker")
                    await asyncio.sleep(0.3)
        finally:
            self.ready = False
            await self.transport.disconnect()

    def application(self):
        @asynccontextmanager
        async def lifespan(app):
            listener = asyncio.create_task(self.run())
            try:
                yield
            finally:
                listener.cancel()
                await asyncio.gather(listener, return_exceptions=True)

        app = api("UMP Worker " + self.name, lifespan=lifespan)

        @app.get("/healthz")
        def check_health():
            if not self.ready or not self.transport.connected:
                raise HTTPException(503, "Worker transport unavailable")
            return {"status": "ok", "service_id": self.name}

        if self.name == "extractor":
            rate_guard = Lock()
            arrivals = []

            @app.post("/direct")
            def direct(document: dict = Depends(read_document), authorization: str = Header(default="")):
                peer = authenticate(authorization, {"analyzer": secret("identity/direct")})
                with rate_guard:
                    at = monotonic()
                    arrivals[:] = [previous for previous in arrivals if at - previous < 1]
                    if len(arrivals) >= 5:
                        raise HTTPException(429, "Direct request rate exceeded")
                    arrivals.append(at)
                check("direct-execution-request", document)
                try:
                    validate_text(document)
                except ValueError as exc:
                    raise ContractError(str(exc)) from exc
                expected = (peer, self.name, self.version, self.manifest["capability"])
                actual = tuple(document[key] for key in ("source_service", "target_service", "service_version", "capability"))
                if actual != expected:
                    raise HTTPException(403, "Direct caller or service pin is unauthorized")
                payload = document["payload"]
                check_contract(self.manifest["input_schema"], payload)
                result = self.handler(payload, {}, 1)
                check_contract(self.manifest["output_schema"], result)
                response = envelope("execution.response", self.name, document["correlation_id"],
                                    cause=document["message_id"], trace=document["trace_context"],
                                    target_service=peer, service_version=self.version, status="succeeded", payload=result)
                check("direct-execution-response", response)
                log.info("direct_request peer=%s service=%s correlation_id=%s", peer, self.name, document["correlation_id"])
                return response

        return app
