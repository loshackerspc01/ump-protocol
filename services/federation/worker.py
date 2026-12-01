"""Run local federation proxies and remote, independently scheduled sample workers."""

from datetime import datetime
import os
from time import sleep

from services.common import secret
from services.distributed.wire import now
from services.workers.sdk import Worker
from ump.ai import ClientError
from ump.distributed import Retryable
from ump.federation import FederationClient
from . import model


class Proxy(Worker):
    def execute(self, command, dependencies):
        client = FederationClient(secret("identity/http"))
        grant = command["execution_id"]
        deadline = datetime.fromisoformat(command["deadline"])
        try:
            job = client.call("/dispatch", method="POST", body={"execution_id": grant, "data": dependencies["source"]})
            path = f"/jobs/{job['execution_id']}?grant={grant}"
            while now() < deadline:
                try:
                    response = client.call(path)
                except ClientError as exc:
                    if exc.status < 500:
                        raise
                else:
                    if response["state"] == "COMPLETED":
                        return response["result"]
                    if response["state"] in model.TERMINAL:
                        raise ValueError("Federated execution terminated")
                sleep(0.4)
        except ClientError as exc:
            if exc.status >= 500:
                raise Retryable("Local gateway unavailable") from exc
            raise
        raise Retryable("Federation deadline elapsed")


name = os.environ["UMP_WORKER"]
kind = name.split("-", 2)[2]
worker = (Proxy(model.PROXY[kind], None) if name.startswith("fed-proxy-")
          else Worker(model.RUNTIME[kind], lambda payload, refs, attempt: model.skill(kind, payload)))
app = worker.application()
