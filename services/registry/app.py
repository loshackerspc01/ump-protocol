"""Manifest registration and deterministic capability discovery."""

from contextlib import asynccontextmanager
from hmac import compare_digest
import os

from fastapi import Depends, Header, HTTPException
from psycopg.types.json import Jsonb

from services.builtin import NORMALIZER
from services.common import api, connect, read_document, secret
from services.contracts import check

ROLE = "ump_registry"


def register(manifest: dict) -> bool:
    check("manifest", manifest)
    identity = (manifest["service_id"], manifest["service_version"])
    with connect(ROLE) as db:
        inserted = db.execute(
            """
            INSERT INTO registry.manifests (service_id, service_version, capability, manifest)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (service_id, service_version) DO NOTHING
            RETURNING service_id
            """,
            (*identity, manifest["capability"], Jsonb(manifest)),
        ).fetchone()
        if inserted:
            return True
        previous = db.execute(
            "SELECT manifest FROM registry.manifests WHERE service_id = %s AND service_version = %s",
            identity,
        ).fetchone()
        if previous["manifest"] != manifest:
            raise HTTPException(409, "Service identity already has a different manifest")
    return False


@asynccontextmanager
async def lifespan(app: object):
    register(NORMALIZER)
    yield


app = api("UMP Registry", lifespan=lifespan)


@app.get("/healthz")
def health():
    with connect(ROLE) as db:
        db.execute("SELECT 1 FROM registry.manifests LIMIT 1")
    return {"status": "ok"}


def authorize_registration(authorization: str = Header(default="")) -> None:
    expected = f"Bearer {secret('registration/token')}".encode()
    if not compare_digest(authorization.encode(), expected):
        raise HTTPException(401, "Registry registration requires a bearer token", {"WWW-Authenticate": "Bearer"})


@app.post("/manifests", dependencies=[Depends(authorize_registration)])
def add_manifest(manifest: dict = Depends(read_document)):
    return {"created": register(manifest), "manifest": manifest}


@app.get("/capabilities/{capability}")
def discover(
    capability: str,
    service_id: str | None = None,
    version: str | None = None,
):
    check("identifier", capability)
    if (service_id is None) != (version is None):
        raise HTTPException(422, "service_id and version must be supplied together")
    statement = "SELECT manifest FROM registry.manifests WHERE capability = %s"
    params = (capability,)
    if service_id is not None:
        check("identifier", service_id)
        check("version", version)
        statement += " AND service_id = %s AND service_version = %s"
        params += (service_id, version)
    statement += """
        ORDER BY string_to_array(service_version, '.')::integer[] DESC, service_id COLLATE "C"
        LIMIT 1
    """
    with connect(ROLE) as db:
        row = db.execute(statement, params).fetchone()
    if row is None:
        raise HTTPException(404, "Capability unavailable")
    return row["manifest"]


# The 0.1 binding remains available on either Compose profile.
if os.environ.get("UMP_DISTRIBUTED") == "1":
    from services.distributed import registry as distributed_registry

    @app.post("/distributed/manifests", dependencies=[Depends(authorize_registration)])
    def add_distributed_manifest(manifest: dict = Depends(read_document)):
        return {"created": distributed_registry.register(manifest), "manifest": manifest}

    @app.get("/distributed/capabilities/{capability}")
    def discover_distributed(capability: str, service_id: str | None = None, version: str | None = None):
        return distributed_registry.discover(capability, service_id, version)
