"""Load the trusted capability configured for this container."""

import os

from .sample import SERVICES
from .sdk import Worker

identity = os.environ["UMP_WORKER"]
if identity == "cognitive-reporter":
    from services.cognitive.worker import WORKER

    manifest, handler = WORKER
elif identity == "adaptive-analyzer":
    from services.adaptive.model import WORKER

    manifest, handler = WORKER
elif identity not in SERVICES:
    from services.factory.workers import STATIC_WORKERS

    manifest, handler = STATIC_WORKERS[identity]
else:
    manifest, handler = SERVICES[identity]
app = Worker(manifest, handler).application()
