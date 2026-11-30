"""Deterministic errors used only by the integration-test Compose overlay."""

from pathlib import Path
from time import monotonic, sleep

from services.workers.sample import SERVICES
from ump.distributed import Retryable
from services.workers.sdk import Worker


def fault_handler(payload, refs, attempt):
    if payload["text"] == "retry-always" or (payload["text"] == "retry-once" and attempt == 1):
        raise Retryable()
    if payload["text"] == "slow":
        sleep(5)
    if payload["text"] == "restart-first" and attempt == 1:
        sleep(20)
    if payload["text"] == "await-corruption":
        release = Path("/tmp/ump-release-artifact")
        deadline = monotonic() + 35
        while not release.exists():
            if monotonic() >= deadline:
                raise RuntimeError("Corruption probe never released the worker")
            sleep(0.05)
        release.unlink()
    return payload


app = Worker(SERVICES["echo"][0], fault_handler).application()
