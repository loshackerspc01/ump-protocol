"""Bounded HTTP client for reference Registry discovery."""

import http.client
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import quote, urlencode

from fastapi import HTTPException

from services.common import MAX_DOCUMENT_BYTES
from services.contracts import check


@contextmanager
def registry_get(path: str, *, trace=None) -> Iterator[http.client.HTTPResponse]:
    connection = http.client.HTTPConnection(os.environ["UMP_REGISTRY_HOST"], 8080, timeout=2)
    try:
        headers = {"traceparent": trace["traceparent"]} if trace else {}
        if trace and "tracestate" in trace:
            headers["tracestate"] = trace["tracestate"]
        connection.request("GET", path, headers=headers)
        yield connection.getresponse()
    except (OSError, http.client.HTTPException) as exc:
        raise HTTPException(503, "Registry unavailable") from exc
    finally:
        connection.close()


def registry_ready() -> None:
    with registry_get("/healthz") as response:
        if response.status != 200:
            raise HTTPException(503, "Registry unavailable")


def resolve(capability: str, service_id: str | None, version: str | None) -> dict:
    path = "/capabilities/" + quote(capability, safe="")
    if service_id is not None:
        path += "?" + urlencode({"service_id": service_id, "version": version})
    with registry_get(path) as response:
        if response.status == 404:
            raise HTTPException(404, "Capability unavailable")
        if response.status != 200:
            raise HTTPException(503, "Registry unavailable")
        body = response.read(MAX_DOCUMENT_BYTES + 1)
    try:
        if len(body) > MAX_DOCUMENT_BYTES:
            raise ValueError("Oversized manifest")
        manifest = json.loads(body)
        check("manifest", manifest)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(502, "Registry returned an invalid manifest") from exc
    if manifest["capability"] != capability or (
        service_id is not None and (manifest["service_id"], manifest["service_version"]) != (service_id, version)
    ):
        raise HTTPException(502, "Registry returned an unrelated manifest")
    return manifest
