"""Provider-independent, scoped client for the UMP reference HTTP interfaces."""

from dataclasses import dataclass, field
from hashlib import sha256
import http.client
import json
from urllib.parse import quote
from uuid import UUID


class ClientError(Exception):
    def __init__(self, status: int):
        super().__init__(f"UMP endpoint returned {status}")
        self.status = status


def outbound(host: str, path: str, *, port=8080, method="GET", token=None, body=None,
             secure=False, timeout=5, maximum=262_144):
    transport = http.client.HTTPSConnection if secure else http.client.HTTPConnection
    connection = transport(host, port, timeout=timeout)
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
        headers["Content-Type"] = "application/json"
    try:
        connection.request(method, path, body=data, headers=headers)
        response = connection.getresponse()
        if response.status >= 400:
            raise ClientError(response.status)
        result = response.read(maximum + 1)
        if len(result) > maximum:
            raise ClientError(502)
        return result, response.headers
    except (OSError, http.client.HTTPException) as exc:
        raise ClientError(503) from exc
    finally:
        connection.close()


def identifier(value: str) -> str:
    return str(UUID(value))


@dataclass(frozen=True)
class UMPClient:
    token: str = field(repr=False)
    factory_enabled: bool = False

    def capability(self, name: str, *, service=None, version=None) -> dict | None:
        path = "/distributed/capabilities/" + quote(name, safe="")
        if service is not None:
            path += f"?service_id={quote(service, safe='')}&version={quote(version, safe='')}"
        try:
            raw, headers = outbound("registry", path, token=self.token)
        except ClientError as exc:
            if exc.status != 404:
                raise
            return None
        manifest = json.loads(raw)
        if "X-UMP-Image-Digest" in headers:
            manifest["image_digest"] = headers["X-UMP-Image-Digest"]
        return manifest

    def submit(self, workflow: dict) -> str:
        raw, _ = outbound("runtime", "/distributed/workflows", method="POST", token=self.token, body=workflow)
        return json.loads(raw)["workflow_id"]

    def status(self, workflow_id: str) -> dict:
        raw, _ = outbound("runtime", f"/distributed/workflows/{identifier(workflow_id)}", token=self.token)
        return json.loads(raw)

    def cancel(self, workflow_id: str) -> dict:
        raw, _ = outbound("runtime", f"/distributed/workflows/{identifier(workflow_id)}/cancel",
                          method="POST", token=self.token)
        return json.loads(raw)

    def artifact(self, reference: dict) -> dict:
        path = f"/objects/{identifier(reference['artifact_id'])}/data"
        raw, _ = outbound("artifact-store", path, token=self.token)
        if len(raw) != reference["size_bytes"] or sha256(raw).hexdigest() != reference["checksum_sha256"]:
            raise ClientError(502)
        return json.loads(raw)

    def pending_capability(self, workflow_id: str, task_id: str) -> dict | None:
        if not self.factory_enabled:
            return None
        try:
            raw, _ = outbound("factory", f"/waiting/{identifier(workflow_id)}/{quote(task_id, safe='')}", token=self.token)
            request_id = json.loads(raw)["request_id"]
            raw, _ = outbound("factory", f"/requests/{identifier(request_id)}", token=self.token)
            return json.loads(raw)
        except ClientError as exc:
            if exc.status != 404:
                raise
            return None


@dataclass(frozen=True)
class CognitiveClient:
    """Client surface for authenticated cognitive requests and durable events."""
    token: str = field(repr=False)
    host: str = "cognitive"

    def call(self, path: str, *, method="GET", body=None):
        raw, _ = outbound(self.host, "/v1" + path, method=method, body=body, token=self.token)
        return json.loads(raw) if raw else None

    def submit(self, document):
        return self.call("/cognitive/requests", method="POST", body=document)

    def status(self, request_id):
        return self.call(f"/cognitive/requests/{identifier(request_id)}")

    def events(self, request_id, after=0):
        return self.call(f"/cognitive/requests/{identifier(request_id)}/events?after={int(after)}")

    def cancel(self, request_id):
        return self.call(f"/cognitive/requests/{identifier(request_id)}/cancel", method="POST")


    def capabilities(self):
        return self.call("/cognitive/capabilities")

    def contract(self, name):
        return self.call(f"/cognitive/contracts/{quote(name, safe='')}")

    def approval(self, request_id):
        return self.call(f"/cognitive/requests/{identifier(request_id)}/approval")

    def budget(self, request_id):
        return self.call(f"/cognitive/requests/{identifier(request_id)}/budget")

    def artifacts(self, request_id):
        return self.call(f"/cognitive/requests/{identifier(request_id)}/artifacts")
