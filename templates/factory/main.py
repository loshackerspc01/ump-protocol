"""Entrypoint of a service produced from the trusted statistics template."""

import json
import os
from pathlib import Path

import uvicorn
from fastapi import Depends

from services.common import api, read_document
from services.contracts import check_contract
from services.workers.sdk import Worker
from handlers import statistics

manifest = json.loads(Path(__file__).parents[1].joinpath("manifest.json").read_text())

if os.environ.get("UMP_VALIDATE_ONLY") == "1":
    app = api("Isolated statistics conformance")

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.post("/execute")
    def execute(document: dict = Depends(read_document)):
        check_contract(manifest["dependencies"]["source"], document)
        result = statistics({}, {"source": document}, 1)
        check_contract(manifest["output_schema"], result)
        return result
else:
    app = Worker(manifest, statistics).application()

    @app.get("/identity")
    def identity():
        return {"service_id": manifest["service_id"], "service_version": manifest["service_version"]}

uvicorn.run(app, host="0.0.0.0", port=8080, proxy_headers=False, limit_concurrency=8)
