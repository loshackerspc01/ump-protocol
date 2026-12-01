"""Deterministic errors used only by the integration-test Compose overlay."""

from pathlib import Path
from time import monotonic, sleep
from uuid import UUID

from services.workers.sample import SERVICES
from ump.distributed import Retryable
from services.workers.sdk import Worker



def release_path(workflow_id):
    return Path("/tmp") / f"ump-release-{UUID(workflow_id)}"


def await_release(workflow_id):
    release = release_path(workflow_id)
    deadline = monotonic() + 50
    while not release.exists():
        if monotonic() >= deadline:
            raise RuntimeError("Fault fixture never received its release signal")
        sleep(0.05)
    release.unlink()


def fault_handler(payload, refs, attempt):
    mode, _, workflow_id = payload["text"].partition(":")
    if mode == "retry-always" or (mode == "retry-once" and attempt == 1):
        raise Retryable()
    if mode == "slow":
        sleep(5)
    if mode == "await-corruption" or (mode == "restart-first" and attempt == 1):
        await_release(workflow_id)
    return payload


app = Worker(SERVICES["echo"][0], fault_handler).application()
