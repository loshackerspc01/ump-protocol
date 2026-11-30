"""Copy this trusted worker into an operator-built image with its own manifest."""

import json
from pathlib import Path

from services.workers.sdk import Worker

manifest = json.loads(Path(__file__).with_name("manifest.json").read_text())


def run(payload, dependencies, attempt):
    return {"text": payload["text"].strip()}


app = Worker(manifest, run).application()
