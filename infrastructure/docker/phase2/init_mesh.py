"""Generate separate, persistent development credentials and broker ACLs."""

import json
import os
from pathlib import Path
from secrets import token_hex, token_urlsafe
from tempfile import NamedTemporaryFile

ROOT = Path("/run/ump")
WORKERS = ("extractor", "analyzer", "classifier", "aggregator", "echo")
if os.environ.get("UMP_FACTORY") == "1":
    WORKERS += ("normalizer", "report-generator", "stats-v1", "stats-v2")
COGNITIVE = os.environ.get("UMP_COGNITIVE") == "1"
if COGNITIVE:
    WORKERS += ("cognitive-reporter",)
ADAPTIVE = os.environ.get("UMP_ADAPTIVE") == "1"
if ADAPTIVE:
    WORKERS += ("adaptive-analyzer",)
FEDERATION = os.environ.get("UMP_FEDERATION") == "1"
FED_WORKERS = ("fed-proxy-classifier", "fed-proxy-analyzer", "fed-export-classifier", "fed-export-analyzer")
if FEDERATION:
    WORKERS += FED_WORKERS
IDENTITIES = (*WORKERS, "runtime", "client", "observer", "dispatcher", "bus-admin")


def persist(path: str, value: str) -> str:
    target = ROOT / path
    if not target.exists():
        with NamedTemporaryFile(dir=target.parent, mode="w", encoding="ascii") as pending:
            pending.write(value + "\n")
            pending.flush()
            os.fsync(pending.fileno())
            try:
                os.link(pending.name, target)
            except FileExistsError:
                pass
    return target.read_text(encoding="ascii").strip()


def replace(path: str, value: str) -> None:
    target = ROOT / path
    with NamedTemporaryFile(dir=target.parent, mode="w", encoding="ascii", delete=False) as pending:
        pending.write(value)
    os.replace(pending.name, target)


def permissions(name, password, publish):
    return {"user": name, "password": password, "permissions": {
        "publish": {"allow": publish}, "subscribe": {"allow": [f"_INBOX.{name}.>"]},
    }}


def consumer_access(consumer):
    return [f"$JS.API.CONSUMER.INFO.UMP.{consumer}", f"$JS.API.CONSUMER.MSG.NEXT.UMP.{consumer}",
            f"$JS.ACK.UMP.{consumer}.>", f"$JS.ACK.*.*.UMP.{consumer}.>"]


tokens = {name: persist(f"{name}/http", token_urlsafe(32)) for name in IDENTITIES}
nats = {name: persist(f"{name}/nats", token_urlsafe(32)) for name in (*WORKERS, "runtime", "dispatcher", "bus-admin")}
for role in ("artifact", "dispatcher"):
    persist(f"{role}/password", token_urlsafe(32))

users = [
    {"user": "bus-admin", "password": nats["bus-admin"]},
    permissions("runtime", nats["runtime"], consumer_access("runtime")),
    permissions("dispatcher", nats["dispatcher"], ["ump.command.>", "ump.event.>", "ump.dead.>"]),
]
for worker in WORKERS:
    users.append(permissions(worker, nats[worker], [
        f"ump.result.{worker}", f"ump.health.{worker}", f"ump.dead.worker.{worker}", *consumer_access(worker),
    ]))

if ADAPTIVE:
    users.append(permissions("adaptive", persist("adaptive/nats", token_urlsafe(32)), consumer_access("adaptive")))

# A stable configuration is generated from the previously persisted passwords.
replace("broker/nats.conf", json.dumps({
    "port": 4222, "http_port": 8222, "max_payload": 65536, "max_connections": 64, "debug": False,
    "jetstream": {"store_dir": "/data", "max_mem_store": 33554432, "max_file_store": 134217728},
    "authorization": {"users": users},
}))
owners = {}
clients = {}
scoped = {}
artifact_readers = {}
if FEDERATION:
    persist("federation/password", token_urlsafe(32))
    owners["federation-runtime"] = persist("federation/runtime-token", token_urlsafe(32))
    persist("federation-admin/token", token_urlsafe(32))
    persist("federation-read/token", token_urlsafe(32))
    replace("federation/proxies.json", json.dumps({name: tokens[name] for name in FED_WORKERS if name.startswith("fed-proxy-")}))
if COGNITIVE:
    principals = ("tenant-a.client", "tenant-b.client")
    owners.update({name: persist(f"cognitive/{name}.upstream", token_urlsafe(32)) for name in principals})
    clients = {name: persist(f"cognitive/{name}.http", token_urlsafe(32)) for name in principals}
    replace("cognitive/upstream.json", json.dumps({name: owners[name] for name in principals}))
    replace("cognitive/clients.json", json.dumps(clients))
    replace("cognitive-test/clients.json", json.dumps(clients))
    persist("cognitive/password", token_urlsafe(32))
    persist("external/token", token_urlsafe(32))
if ADAPTIVE:
    for role in ("adaptive", "adaptive-validator", "adaptive-policy"):
        persist(f"{role}/password", token_urlsafe(32))
    scoped = {principal: persist(f"adaptive/{principal}.http", token_urlsafe(32))
              for principal in ("tenant-a.client", "tenant-b.client")}
    approval = {"adaptive-operator": persist("adaptive-policy/http", token_urlsafe(32))}
    replace("adaptive/clients.json", json.dumps(scoped))
    replace("adaptive-policy/operators.json", json.dumps(approval))
    replace("adaptive-test/clients.json", json.dumps(scoped))
    replace("adaptive-test/operators.json", json.dumps(approval))
    owners["adaptive-experiment"] = persist("experiment/token", token_urlsafe(32))
    artifact_readers["adaptive-evidence"] = persist("adaptive-evidence/token", token_urlsafe(32))
if os.environ.get("UMP_STUDIO") == "1":
    persist("studio/password", token_urlsafe(32))
    accounts = {}
    for actor, principal, role in (
        ("developer-a", "tenant-a.client", "developer"),
        ("approver-a", "tenant-a.client", "approver"),
        ("viewer-b", "tenant-b.client", "viewer"),
    ):
        key = persist(f"studio/{actor}.http", token_urlsafe(32))
        accounts[actor] = {"owner": principal, "role": role, "token": key}
    upstreams = {}
    for principal in ("tenant-a.client", "tenant-b.client"):
        if principal not in owners:
            owners[principal] = persist(f"studio/{principal}.runtime", token_urlsafe(32))
        upstreams[principal] = {"runtime": owners[principal], "cognitive": clients.get(principal), "adaptive": scoped.get(principal)}
    replace("studio/accounts.json", json.dumps(accounts))
    replace("studio/upstream.json", json.dumps(upstreams))
    replace("studio-test/accounts.json", json.dumps(accounts))
replace("runtime-auth/identities.json", json.dumps({k: tokens[k] for k in ("client", "observer")} | owners))
replace("artifact-auth/identities.json", json.dumps({k: tokens[k] for k in (*WORKERS, "client", "observer", "runtime")} | owners | artifact_readers))
peer_token = persist("analyzer/direct", token_urlsafe(32))
replace("extractor/direct", peer_token)
persist("object/access", "GK" + token_hex(16))
persist("object/secret", token_hex(32))
rpc = persist("object/rpc", token_hex(32))
replace("object/garage.toml", f"""
metadata_dir = "/data/meta"
data_dir = "/data/objects"
db_engine = "lmdb"
replication_factor = 1
rpc_bind_addr = "127.0.0.1:3901"
rpc_public_addr = "127.0.0.1:3901"
rpc_secret = "{rpc}"

[s3_api]
s3_region = "garage"
api_bind_addr = "0.0.0.0:3900"
""")

if os.environ.get("UMP_FACTORY") == "1":
    for role in ("factory", "builder", "validator", "policy", "controller"):
        persist(f"{role}/password", token_urlsafe(32))
    for role in ("policy", "controller"):
        token = persist(f"{role}/token", token_urlsafe(32))
        replace(f"operators/{role}", token)
    persist("approval/signing-key", token_urlsafe(48))
