"""Shared HTTP and database boundaries for the Compose reference services."""

import json
import os
from pathlib import Path

import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row

from .contracts import ContractError

MAX_DOCUMENT_BYTES = 65_536


def secret(name: str) -> str:
    return (Path("/run/ump") / name).read_text(encoding="ascii").strip()


def connect(role: str):
    return psycopg.connect(
        host=os.environ["UMP_DB_HOST"],
        dbname="ump",
        user=role,
        password=secret("database/password"),
        connect_timeout=3,
        options="-c statement_timeout=5000 -c lock_timeout=4000",
        row_factory=dict_row,
    )


def json_bytes(value: object) -> bytes:
    return json.dumps(value, allow_nan=False, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def unique_members(pairs: list[tuple[str, object]]) -> dict:
    members = dict(pairs)
    if len(members) != len(pairs):
        raise ValueError("Duplicate JSON object key")
    return members


async def read_document(request: Request) -> dict:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Expected application/json")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_DOCUMENT_BYTES:
            raise HTTPException(413, "JSON document exceeds 65536 bytes")
        data.extend(chunk)
    try:
        document = json.loads(data.decode("utf-8"), object_pairs_hook=unique_members)
        # Reject non-finite numbers and unpaired surrogates before validation or storage.
        json_bytes(document)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(400, "Invalid UTF-8 JSON document") from exc
    if not isinstance(document, dict):
        raise HTTPException(422, "Expected a JSON object")
    return document


def api(title: str, **kwargs) -> FastAPI:
    app = FastAPI(title=title, docs_url=None, redoc_url=None, openapi_url=None, **kwargs)

    @app.get("/livez")
    async def live():
        return {"status": "ok"}

    @app.exception_handler(ContractError)
    async def invalid_document(request: Request, exc: ContractError):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(psycopg.OperationalError)
    async def unavailable_database(request: Request, exc: psycopg.OperationalError):
        return JSONResponse({"detail": "Database unavailable"}, status_code=503)

    return app
