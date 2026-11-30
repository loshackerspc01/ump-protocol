"""Shared limits and envelope construction for the distributed profile."""

from datetime import datetime, timezone
from hashlib import sha256
import json
from uuid import NAMESPACE_URL, uuid4, uuid5

from psycopg.types.json import Jsonb

from services.common import MAX_DOCUMENT_BYTES, json_bytes, unique_members
from services.contracts import check

MAX_ARTIFACT_BYTES = 262_144
MAX_INLINE_BYTES = 32_768
MAX_ACTIVE_ATTEMPTS = 8
MAX_ACTIVE_WORKFLOWS = 16


def now() -> datetime:
    return datetime.now(timezone.utc)


def stamp(at: datetime) -> str:
    return at.isoformat().replace("+00:00", "Z")


def stable_id(execution_id: str, purpose: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"urn:ump:{execution_id}:{purpose}"))


def envelope(kind: str, source: str, correlation_id: object, *, trace=None, message_id=None, cause=None, **fields):
    document = {
        "protocol_version": "0.2", "schema_version": "1", "message_type": kind,
        "message_id": message_id or str(uuid4()), "timestamp": stamp(now()),
        "source_service": source, "correlation_id": str(correlation_id), **fields,
    }
    if trace is not None:
        document["trace_context"] = trace
    if cause is not None:
        document["causation_id"] = str(cause)
    return document


def validate_text(value) -> None:
    pending = [value]
    while pending:
        part = pending.pop()
        if isinstance(part, str) and "\x00" in part:
            raise ValueError("U+0000 is outside the distributed JSON profile")
        if isinstance(part, dict):
            pending.extend(part)
            pending.extend(part.values())
        elif isinstance(part, list):
            pending.extend(part)


def decode(body: bytes, *, maximum=MAX_DOCUMENT_BYTES):
    if len(body) > maximum:
        raise ValueError("Document exceeds byte limit")
    value = json.loads(body.decode(), object_pairs_hook=unique_members)
    json_bytes(value)
    validate_text(value)
    return value


def digest(body: bytes) -> str:
    return sha256(body).hexdigest()


def enqueue(db, subject: str, schema: str, document: dict) -> None:
    check(schema, document)
    if len(json_bytes(document)) > MAX_DOCUMENT_BYTES:
        raise ValueError("Outbox document exceeds byte limit")
    db.execute(
        "INSERT INTO distributed.outbox (message_id, subject, body) VALUES (%s, %s, %s)",
        (document["message_id"], subject, Jsonb(document)),
    )


def task_subject(service: str, version: str) -> str:
    return f"ump.command.{service}.{version.replace('.', '_')}"


def structured_error(code: str, message: str, retryable=False) -> dict:
    return {"code": code, "message": message, "retryable": retryable}
