"""Distributed manifest admission and Registry lookup."""

import json
from urllib.parse import quote, urlencode
from uuid import uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from services.common import MAX_DOCUMENT_BYTES, connect
from services.contracts import SCHEMA_IDS, check
from services.runtime.registry import registry_get
from .wire import enqueue, envelope


def register(manifest: dict) -> bool:
    check("distributed-manifest", manifest)
    required_schemas = {manifest["input_schema"], manifest["output_schema"], *manifest["dependencies"].values()}
    if required_schemas - SCHEMA_IDS.keys():
        raise HTTPException(422, "Manifest references a schema outside the installed catalog")
    identity = (manifest["service_id"], manifest["service_version"])
    with connect("ump_registry") as db:
        inserted = db.execute("""
            INSERT INTO distributed.bindings (service_id, version, capability, manifest)
            VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING service_id
        """, (*identity, manifest["capability"], Jsonb(manifest))).fetchone()
        if inserted is not None:
            event = envelope("service.registered", "registry", uuid4(),
                             target_service=identity[0], service_version=identity[1])
            enqueue(db, "ump.event.service.registered", "service-health-event", event)
            return True
        previous = db.execute(
            "SELECT manifest FROM distributed.bindings WHERE service_id = %s AND version = %s", identity
        ).fetchone()
        if previous["manifest"] != manifest:
            raise HTTPException(409, "Service identity already has a different manifest")
    return False


def discover(capability: str, service_id: str | None, version: str | None):
    check("identifier", capability)
    if (service_id is None) != (version is None):
        raise HTTPException(422, "Supply service_id and version together")
    if service_id is not None:
        check("identifier", service_id)
        check("version", version)
    with connect("ump_registry") as db:
        row = db.execute("""
            SELECT manifest FROM distributed.bindings WHERE capability = %s
              AND (%s::text IS NULL OR (service_id = %s AND version = %s))
            ORDER BY string_to_array(version, '.')::integer[] DESC, service_id COLLATE "C" LIMIT 1
        """, (capability, service_id, service_id, version)).fetchone()
    if row is None:
        raise HTTPException(404, "Distributed capability unavailable")
    return row["manifest"]


def resolve(task: dict, *, trace=None) -> dict | None:
    path = "/distributed/capabilities/" + quote(task["capability"], safe="")
    if "target_service" in task:
        path += "?" + urlencode({"service_id": task["target_service"], "version": task["service_version"]})
    with registry_get(path, trace=trace) as response:
        if response.status == 404:
            return None
        if response.status != 200:
            raise HTTPException(503, "Distributed Registry unavailable")
        body = response.read(MAX_DOCUMENT_BYTES + 1)
    try:
        if len(body) > MAX_DOCUMENT_BYTES:
            raise ValueError("Oversized registry response")
        manifest = json.loads(body)
        check("distributed-manifest", manifest)
        if manifest["capability"] != task["capability"]:
            raise ValueError("Incorrect capability")
        if "target_service" in task and (manifest["service_id"], manifest["service_version"]) != (
            task["target_service"], task["service_version"]
        ):
            raise ValueError("Incorrect service pin")
    except (ValueError, RecursionError) as exc:
        raise HTTPException(502, "Invalid distributed Registry response") from exc
    return manifest
