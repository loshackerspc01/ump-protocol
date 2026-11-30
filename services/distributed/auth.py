"""Scoped HTTP identities and bounded calls between reference containers."""

import http.client
from hmac import compare_digest
import json
import os

from fastapi import HTTPException

from services.common import json_bytes, secret
from .wire import MAX_ARTIFACT_BYTES


def principals() -> dict:
    return json.loads(secret("auth/identities.json"))


def authenticate(header: str, allowed: dict) -> str:
    presented = header.encode()
    for principal, token in allowed.items():
        if compare_digest(presented, f"Bearer {token}".encode()):
            return principal
    raise HTTPException(401, "Valid scoped credentials are required", {"WWW-Authenticate": "Bearer"})


def client_token() -> str:
    return secret("identity/http")


def call(host: str, path: str, *, method="GET", token=None, body=None, attempt=None, trace=None, timeout=3):
    headers = {}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    if attempt is not None:
        headers["X-UMP-Execution"] = attempt
    if trace is not None:
        headers["traceparent"] = trace["traceparent"]
        if "tracestate" in trace:
            headers["tracestate"] = trace["tracestate"]
    if body is not None:
        headers["Content-Type"] = "application/json"
    connection = http.client.HTTPConnection(host, 8080, timeout=timeout)
    try:
        connection.request(method, path, body=json_bytes(body) if body is not None else None, headers=headers)
        response = connection.getresponse()
        data = response.read(MAX_ARTIFACT_BYTES + 1)
        if len(data) > MAX_ARTIFACT_BYTES:
            raise OSError("Oversized service response")
        return response.status, data
    except http.client.HTTPException as exc:
        raise OSError("Service connection interrupted") from exc
    finally:
        connection.close()


def artifacts(path: str, **kwargs):
    return call(os.environ.get("UMP_ARTIFACT_HOST", "artifact-store"), path, token=client_token(), **kwargs)
