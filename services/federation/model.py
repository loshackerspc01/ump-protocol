"""Immutable capability allowlist, canonical payloads, and operator-configured peers."""

from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import ssl
from uuid import UUID, uuid5, uuid4

from fastapi import HTTPException


from services.common import connect, json_bytes, secret
from services.contracts import ContractError, SCHEMAS, check, check_contract
from services.distributed.wire import now, stamp, validate_text
from services.workers.sample import analyze, classify, manifest, schema
from ump.ai import ClientError, UMPClient
from ump.federation import PeerTransport

ROOT = Path("/run/ump/federation-config")
NAMESPACE = UUID("b9d53d30-73ce-49d4-9253-b7c69fa7a5a9")
VERSION = "0.7"
CLASSIFICATION = "public-synthetic"
EVENT_BRIDGE = {"transfer.verified", "execution.accepted", "execution.completed", "execution.failed", "execution.cancelled"}
TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}
POLICY_VERSION = "federation-allowlist/1"
RUNTIME = {
    kind: manifest(f"fed-export-{kind}", "text", output, {}) | {"capability": f"federation.{kind}"}
    for kind, output in (("classifier", "label"), ("analyzer", "analysis"))
}
PROXY = {
    kind: manifest(f"fed-proxy-{kind}", "empty", output, {"source": "text"}) | {
        "capability": f"remote.{kind}", "input_schema": SCHEMAS["federation-classification"]["$id"],
    }
    for kind, output in (("classifier", "label"), ("analyzer", "analysis"))
}


def skill(kind, payload):
    return (classify if kind == "classifier" else analyze)({}, {"source": payload}, 1)


def db():
    return connect("ump_federation")


def valid_fingerprint(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def config():
    value = json.loads((ROOT / "config.json").read_text())
    identity = value["identity"]
    check("federation-identity", identity)
    allowed = set(RUNTIME)
    if (len(value["peers"]) > 8 or set(value["exports"]) - allowed
        or identity["instance_id"] in value["peers"] or not 1 <= value["peer_limit"] <= 8):
        raise ValueError("Invalid federation configuration")
    for peer, settings in value["peers"].items():
        check("identifier", peer)
        if (not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,126}", settings["host"])
            or not valid_fingerprint(settings["fingerprint"])
            or set(settings["imports"] + settings["exports"]) - allowed
            or set(settings["exports"]) - set(value["exports"])):
            raise ValueError("Invalid federation peer policy")
        check("identifier", settings["trust_domain"])
        check("timestamp", settings["expiration"])
    for kind, peer_id in value["routes"].items():
        if kind not in value["peers"][peer_id]["imports"]:
            raise ValueError("Federation route is outside the import allowlist")
    return value


def own():
    value = config()["identity"]
    if datetime.fromisoformat(value["identity_expiration"]) <= now():
        raise HTTPException(403, "Local identity has expired")
    return value


def runtime():
    return UMPClient(secret("database/runtime-token"))


def digest(value):
    return sha256(json_bytes(value)).hexdigest()


def certificate_hash(pem):
    return sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()


def transport(record):
    return PeerTransport(record["host"], record["fingerprint"],
                         str(ROOT / "cert.pem"), str(ROOT / "key.pem"), str(ROOT / "ca.pem"))


def init(connection):
    value = config()
    if certificate_hash((ROOT / "cert.pem").read_text()) != value["identity"]["public_identity"]:
        raise RuntimeError("Local configuration fingerprint differs from certificate")
    for identity, settings in sorted(value["peers"].items()):
        connection.execute("INSERT INTO federation.peers(id,fingerprint) VALUES (%s,%s) ON CONFLICT(id) DO NOTHING",
                           (identity, settings["fingerprint"]))


def peer(connection, identity, *, available=True):
    settings = config()["peers"].get(identity)
    row = connection.execute("SELECT * FROM federation.peers WHERE id=%s", (identity,)).fetchone() if settings else None
    if not row:
        raise HTTPException(403, "Peer is outside the explicit allowlist")
    if available and (row["state"] == "REVOKED" or datetime.fromisoformat(settings["expiration"]) <= now()):
        raise HTTPException(403, "Peer authorization is revoked or expired")
    return settings | row


def audit(connection, kind, *, peer_id=None, run=None, correlation=None):
    identity = str(uuid4())
    document = {"message_id": identity, "instance_id": config()["identity"]["instance_id"],
                "timestamp": stamp(now()), "event": kind}
    if peer_id:
        document["peer_id"] = peer_id
    if correlation:
        document["correlation_id"] = str(correlation)
    check("federation-event", document)
    connection.execute("""
        INSERT INTO federation.events(message_id,peer_id,correlation_id,run_id,kind) VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT(kind,run_id) DO NOTHING
    """, (identity, peer_id, correlation, run, kind))


def global_id(instance, kind):
    return f"ump://{instance}/data/{RUNTIME[kind]['capability']}@{RUNTIME[kind]['service_version']}"


def record_capability(instance, region, kind, expiry):
    managed = RUNTIME[kind]
    out = {"instance_id": instance, "service_namespace": "data", "reference": global_id(instance, kind),
           "capability_id": managed["capability"], "service_id": managed["service_id"],
           "service_version": managed["service_version"], "input_schema": managed["input_schema"],
           "output_schema": managed["output_schema"], "classification": CLASSIFICATION,
           "required_permissions": [], "region": region, "max_input_bytes": 32768}
    out |= {"expiration": stamp(expiry), "catalog_version": digest(out)}
    check("federation-capability", out)
    return out


def artifact(value, source, target, workflow, artifact_id, schema_uri):
    data = json_bytes(value)
    return {"artifact_id": str(artifact_id), "reference": f"ump-artifact://{source}/{artifact_id}", "source_instance_id": source, "destination_instance_id": target,
            "workflow_id": str(workflow), "content_type": "application/json", "size_bytes": len(data),
            "checksum_sha256": sha256(data).hexdigest(), "classification": CLASSIFICATION,
            "schema_uri": schema_uri, "data": value}


def verify_artifact(document, source, target, workflow, schema_uri):
    check("federation-artifact", document)
    expected = (source, target, str(workflow), CLASSIFICATION, schema_uri)
    actual = tuple(document[key] for key in ("source_instance_id", "destination_instance_id", "workflow_id",
                                               "classification", "schema_uri"))
    if actual != expected or document["reference"] != f"ump-artifact://{source}/{document['artifact_id']}":
        raise HTTPException(403, "Artifact scope or classification was denied")
    canonical = json_bytes(document["data"])
    if len(canonical) != document["size_bytes"] or sha256(canonical).hexdigest() != document["checksum_sha256"]:
        raise ContractError("Artifact size or checksum verification failed")
    try:
        validate_text(document["data"])
    except ValueError as exc:
        raise ContractError("Artifact text is outside the runtime profile") from exc
    check_contract(schema_uri, document["data"])
    return document["data"]


def remote_workflow(peer_id, job, kind):
    manifest = RUNTIME[kind]
    identity = uuid5(NAMESPACE, f"{peer_id}:{job['idempotency_key']}")
    doc = {"workflow_id": str(identity), "correlation_id": job["correlation_id"],
           "timeout_seconds": max(2, job["budget_seconds"]), "tasks": [
               {"task_id": "execute", "capability": manifest["capability"], "target_service": manifest["service_id"],
                "service_version": manifest["service_version"], "dependencies": {}, "timeout_seconds": job["budget_seconds"],
                "max_attempts": 1, "payload": job["artifact"]["data"]},
           ]}
    if "trace_context" in job:
        doc["trace_context"] = job["trace_context"]
    return identity, doc


def submit_pending(db, row, kind):
    identity, definition = remote_workflow(row["peer_id"], row["document"], kind)
    if not row["submitted"]:
        if row["deadline_at"] <= now() or row["cancelled"]:
            return "CANCELLED"
        if runtime().submit(definition) != str(identity):
            raise ClientError(502)
        db.execute("""
            UPDATE federation.incoming SET submitted=true, document=document #- '{artifact,data}'
            WHERE peer_id=%s AND id=%s
        """, (row["peer_id"], row["id"]))
        audit(db, "execution.accepted", peer_id=row["peer_id"], run=identity, correlation=row["correlation_id"])
    return "RUNNING"
