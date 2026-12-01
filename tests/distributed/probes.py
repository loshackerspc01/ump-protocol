"""Broker and S3 probes run only inside authorized disposable test containers."""

import asyncio
import json
import sys
from time import monotonic, sleep
from uuid import uuid4

from botocore.exceptions import ClientError
from nats.errors import TimeoutError

from services.artifacts.app import BUCKET, storage
from services.common import json_bytes, secret
from services.distributed.auth import call
from services.distributed.transport import JetStreamTransport
from services.distributed.wire import digest, envelope, structured_error


async def publish(mode):
    transport = JetStreamTransport("echo")
    await transport.connect()
    try:
        if mode == "acl":
            for subject in ("ump.result.extractor", "ump.command.extractor.0_2_0"):
                try:
                    await transport.publish(subject, b"{}", message_id=str(uuid4()), timeout=0.5)
                except TimeoutError:
                    continue
                raise AssertionError(f"Worker could publish to {subject}")
            print("Per-service broker policy refused foreign results and commands")
            return
        if mode == "invalid":
            await transport.publish("ump.result.echo", b'{"protocol_version":"unknown"}', message_id=str(uuid4()))
            return
        command = json.load(sys.stdin)
        keys = ("workflow_id", "task_id", "execution_id", "attempt", "idempotency_key", "target_service", "service_version")
        fields = {key: command[key] for key in keys}
        event = envelope("task.progress" if mode == "early" else "task.failed", "echo", command["correlation_id"],
                         cause=command["message_id"], trace=command.get("trace_context"), **fields,
                         **({} if mode == "early" else {"error": structured_error("late", "Late test event")}))
        # Different broker IDs exercise the durable inbox even inside the broker deduplication window.
        for _ in range(2):
            await transport.publish("ump.result.echo", json_bytes(event), message_id=str(uuid4()))
    finally:
        await transport.disconnect()


def direct():
    trace = {"traceparent": "00-" + uuid4().hex + "-" + uuid4().hex[:16] + "-01"}
    body = envelope("execution.request", "analyzer", uuid4(), trace=trace, target_service="extractor",
                    service_version="0.2.0", capability="sample.extractor", payload={"text": " peer   request "})
    assert call("extractor", "/direct", method="POST", trace=trace, body=body)[0] == 401
    token = secret("identity/direct")
    assert call("extractor", "/direct", method="POST", token=token, body=body | {"source_service": "classifier"})[0] == 403
    status, data = call("extractor", "/direct", method="POST", trace=trace, body=body, token=token)
    response = json.loads(data)
    assert status == 200 and response["payload"] == {"text": "peer request"}, response
    assert response["causation_id"] == body["message_id"] and response["trace_context"] == trace
    print("Authenticated direct HTTP request succeeded and unauthenticated request was rejected")


def confirm_deleted(key):
    deadline = monotonic() + 10
    while monotonic() < deadline:
        try:
            storage().head_object(Bucket=BUCKET, Key=key)
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                print("Artifact deletion was confirmed in S3")
                return
            raise
        sleep(0.15)
    raise AssertionError("Object was not collected")


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "corrupt":
        key = sys.argv[2]
        response = storage().get_object(Bucket=BUCKET, Key=key)
        with response["Body"] as body:
            original = body.read()
        fixture = json.loads(original)
        assert fixture["text"].startswith("await-corruption:"), "Expected a disposable corruption fixture"
        changed = json_bytes({"text": "A" + fixture["text"][1:]})
        assert len(changed) == len(original) and digest(changed) != digest(original)
        storage().put_object(Bucket=BUCKET, Key=key, Body=changed, ContentType="application/json")
    elif mode == "deleted":
        confirm_deleted(sys.argv[2])
    elif mode == "direct":
        direct()
    else:
        asyncio.run(publish(mode))
