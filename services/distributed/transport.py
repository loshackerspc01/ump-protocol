"""NATS JetStream transport implementing the provider-independent async port."""

import asyncio
from dataclasses import dataclass
from datetime import timedelta
import logging
import os

import nats
from nats.aio.msg import Msg
from nats.errors import TimeoutError as NATSTimeout
from nats.js import api
from nats.js.errors import NotFoundError

from services.common import MAX_DOCUMENT_BYTES, secret
from .wire import task_subject

log = logging.getLogger(__name__)
STREAM = "UMP"
WORKERS = ("extractor", "analyzer", "classifier", "aggregator", "echo")


@dataclass
class JetStreamDelivery:
    message: Msg

    @property
    def subject(self) -> str:
        return self.message.subject

    @property
    def data(self) -> bytes:
        return self.message.data

    async def ack(self) -> None:
        await self.message.ack_sync(timeout=2)

    async def retry(self, *, delay: float) -> None:
        await self.message.nak(delay=delay)

    async def reject(self) -> None:
        await self.message.term()


class JetStreamTransport:
    def __init__(self, identity: str):
        self.identity = identity
        self.connection = None
        self.js = None
        self.subscription = None

    @property
    def connected(self) -> bool:
        return self.connection is not None and self.connection.is_connected

    async def connect(self) -> None:
        async def error_callback(error):
            log.warning("NATS connection error (%s)", type(error).__name__)

        self.connection = await nats.connect(
            os.environ.get("UMP_NATS_URL", "nats://nats:4222"),
            user=self.identity, password=secret("identity/nats"), name=self.identity,
            inbox_prefix=f"_INBOX.{self.identity}".encode(), connect_timeout=2, max_reconnect_attempts=-1,
            reconnect_time_wait=0.5, error_cb=error_callback,
        )
        self.js = self.connection.jetstream()

    async def disconnect(self) -> None:
        if self.connection is not None:
            await self.connection.close()

    async def publish(self, subject: str, data: bytes, *, message_id: str, timeout: float = 2) -> None:
        if len(data) > MAX_DOCUMENT_BYTES:
            raise ValueError("Message exceeds broker byte limit")
        await self.js.publish(subject, data, timeout=timeout, headers={"Nats-Msg-Id": message_id})

    async def request(self, subject: str, data: bytes, *, timeout: float) -> bytes:
        return (await self.connection.request(subject, data, timeout=timeout)).data

    async def subscribe(self, stream: str, consumer: str) -> None:
        self.subscription = await self.js.pull_subscribe_bind(stream=stream, consumer=consumer)

    async def receive(self, *, timeout: float = 1) -> JetStreamDelivery | None:
        try:
            messages = await self.subscription.fetch(1, timeout=timeout)
        except NATSTimeout:
            return None
        return JetStreamDelivery(messages[0])


async def configure():
    transport = JetStreamTransport("bus-admin")
    await transport.connect()
    try:
        js = transport.js
        replicas = int(os.environ.get("UMP_NATS_REPLICAS", "1"))
        if replicas not in (1, 3):
            raise ValueError("The reference supports one or three JetStream replicas")
        config = api.StreamConfig(
            num_replicas=replicas,
            name=STREAM, subjects=["ump.command.>", "ump.result.*", "ump.health.*", "ump.event.>", "ump.dead.>"],
            storage=api.StorageType.FILE, max_age=timedelta(days=2).total_seconds(),
            max_bytes=96 * 1024 * 1024, discard=api.DiscardPolicy.NEW,
            max_msg_size=MAX_DOCUMENT_BYTES, duplicate_window=120,
        )
        try:
            await js.stream_info(STREAM)
        except NotFoundError:
            await js.add_stream(config=config)
        else:
            await js.update_stream(config=config)
        consumers = {"runtime": "ump.result.*"} | {name: task_subject(name, "0.2.0") for name in WORKERS}
        if os.environ.get("UMP_FACTORY") == "1":
            consumers |= {name: task_subject(name, version) for name, version in (
                ("normalizer", "0.2.0"), ("report-generator", "0.2.0"), ("stats-v1", "1.0.0"), ("stats-v2", "1.1.0")
            )}
        if os.environ.get("UMP_COGNITIVE") == "1":
            consumers["cognitive-reporter"] = task_subject("cognitive-reporter", "0.2.0")
        if os.environ.get("UMP_ADAPTIVE") == "1":
            consumers["adaptive"] = "ump.event.adaptive.wake"
            consumers["adaptive-analyzer"] = task_subject("adaptive-analyzer", "0.2.0")
        if os.environ.get("UMP_FEDERATION") == "1":
            consumers |= {name: task_subject(name, "0.2.0") for name in (
                "fed-proxy-classifier", "fed-proxy-analyzer", "fed-export-classifier", "fed-export-analyzer"
            )}
        for name, subject in consumers.items():
            await js.add_consumer(STREAM, config=api.ConsumerConfig(
                durable_name=name, filter_subject=subject, ack_policy=api.AckPolicy.EXPLICIT,
                ack_wait=75, max_ack_pending=8, max_deliver=12,
            ))
    finally:
        await transport.disconnect()


if __name__ == "__main__":
    asyncio.run(configure())
