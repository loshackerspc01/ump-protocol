"""Model independent work long enough to measure overlap on shared CI runners."""
import os
from time import sleep

from services.adaptive.model import WORKER
from services.workers.sample import SERVICES
from services.workers.sdk import Worker

identity = os.environ["UMP_WORKER"]
manifest, implementation = WORKER if identity == "adaptive-analyzer" else SERVICES[identity]


def run(payload, references, attempt):
    # This is synthetic work duration. Runtime still schedules and measures the task.
    sleep(1.5)
    return implementation(payload, references, attempt)


app = Worker(manifest, run).application()
