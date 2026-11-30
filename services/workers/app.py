"""Load the trusted capability configured for this container."""

import os

from .sample import SERVICES
from .sdk import Worker

identity = os.environ["UMP_WORKER"]
manifest, handler = SERVICES[identity]
app = Worker(manifest, handler).application()
