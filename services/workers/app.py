"""Load the trusted capability configured for this container."""

import os

from .sample import SERVICES
from .sdk import Worker

identity = os.environ["UMP_WORKER"]
if identity not in SERVICES:
    from services.factory.workers import STATIC_WORKERS

    manifest, handler = STATIC_WORKERS[identity]
else:
    manifest, handler = SERVICES[identity]
app = Worker(manifest, handler).application()
