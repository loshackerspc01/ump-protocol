"""Deterministic errors used only by the integration-test Compose overlay."""

from time import sleep

from services.workers.sample import SERVICES
from ump.distributed import Retryable
from services.workers.sdk import Worker


def fault_handler(payload, refs, attempt):
    if payload["text"] == "retry-always" or (payload["text"] == "retry-once" and attempt == 1):
        raise Retryable()
    if payload["text"] == "slow" or (payload["text"] == "slow-first" and attempt == 1):
        sleep(5)
    return payload


app = Worker(SERVICES["echo"][0], fault_handler).application()
