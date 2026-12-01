"""Exercise the independently scheduled Federation reference profile."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import sys
from time import monotonic, sleep

from examples import cognitive_demo as cognitive
from examples.distributed_demo import expect
from services.cognitive.planning import NORMALIZER
from services.cognitive.store import BUDGET
from services.common import secret
from services.distributed.auth import call
from services.federation import model
from ump.ai import ClientError
from ump.federation import FederationClient


def reader():
    return FederationClient(secret("federation-read/token"))


def operator():
    return FederationClient(secret("federation-admin/token"))


def register(binding):
    expect(*call("registry", "/distributed/manifests", method="POST", token=secret("registration/token"), body=binding), 200)


def bootstrap(lane, topology):
    if lane == "a":
        cognitive.bootstrap()
        register(NORMALIZER)
        for binding in model.PROXY.values():
            register(binding)
    if lane == "b":
        register(model.RUNTIME["classifier"])
    if lane == "c" or (lane == "b" and topology == "two"):
        register(model.RUNTIME["analyzer"])


def until(operation, message, *, timeout=35):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        result = operation()
        if result:
            return result
        sleep(0.35)
    raise AssertionError(message)


def discover(topology):
    wanted = {model.global_id("ump-b", "classifier"),
              model.global_id("ump-b" if topology == "two" else "ump-c", "analyzer")}

    def ready():
        snap = reader().snapshot()
        return snap if {row["reference"] for row in snap["catalog"]} == wanted else None

    snap = until(ready, "Expected live pinned catalog from configured peers")
    print({"catalog": sorted(wanted), "peer_latency_ms": {row["id"]: row["latency_ms"] for row in snap["peers"]}})


def duration(data):
    return (datetime.fromisoformat(data["updated_at"]) - datetime.fromisoformat(data["created_at"])).total_seconds()


def baseline():
    result = cognitive.client().submit(cognitive.request())
    data, _ = cognitive.result(result["request_id"])
    print({"local_seconds": round(duration(data), 3), "state": data["state"]})


def denied(operation, status):
    try:
        operation()
    except ClientError as exc:
        assert exc.status == status, exc
    else:
        raise AssertionError(f"Expected HTTP {status}")


def sandbox():
    denied(lambda: cognitive.client().submit(cognitive.request(analysis_depth="federated")), 403)
    denied(lambda: reader().revoke_peer("ump-b"), 401)
    denied(lambda: FederationClient("invalid").snapshot(), 401)


def federated_request(**fields):
    return cognitive.request(analysis_depth="federated", privacy="public",
                             federation_classification=model.CLASSIFICATION, **fields)


def submit():
    print(cognitive.client().submit(federated_request())["request_id"])


def workflow(request_id):
    status = cognitive.client().status(request_id)
    plan = status.get("plan")
    return plan["workflow"]["workflow_id"] if plan else None


def partition():
    request_id = cognitive.client().submit(federated_request(resource_budget=BUDGET | {"replans": 0, "workflows": 1}))["request_id"]

    def independent():
        status = cognitive.client().status(request_id)
        if status["state"] in cognitive.TERMINAL:
            raise AssertionError(f"Original workflow ended during the partition: {status['state']}")
        if status["state"] != "EXECUTING":
            return None
        identity = status["plan"]["workflow"]["workflow_id"]
        result = {row["peer_id"]: row for row in reader().executions(identity, "tenant-a.client")["items"]}
        if (result.get("ump-c", {}).get("state") == "COMPLETED"
            and result.get("ump-b", {}).get("state") in ("QUEUED", "RUNNING")
            and result["ump-b"]["tries"] > 0):
            return result
        return None

    rows = until(independent, "C did not finish independently during partition", timeout=65)
    exact_workflow = rows["ump-b"]["workflow_id"]
    print({"independent": rows["ump-c"]["state"], "disconnected_attempts": rows["ump-b"]["tries"],
           "workflow": exact_workflow}, file=sys.stderr)
    print(f"{request_id}:{exact_workflow}")


def verify(request_id, topology, original_workflow=None):
    data, _ = cognitive.result(request_id)
    identity = workflow(request_id)
    rows = reader().executions(identity, "tenant-a.client")["items"]
    denied(lambda: reader().executions(identity, "tenant-b.client"), 404)
    assert len(rows) == 2 and {row["state"] for row in rows} == {"COMPLETED"}, rows
    assert {row["peer_id"] for row in rows} == ({"ump-b"} if topology == "two" else {"ump-b", "ump-c"}), rows
    assert len({row["remote_workflow_id"] for row in rows}) == 2
    assert all(row["correlation_id"] == data["correlation_id"] and row["remote_workflow_id"] != identity
               and row["result_reference"]["destination_instance_id"] == "ump-a"
               and row["result_reference"]["source_instance_id"] == row["peer_id"]
               and row["source_reference"]["classification"] == model.CLASSIFICATION and row["remote_events"] >= 3 for row in rows), rows
    if original_workflow:
        assert identity == original_workflow, (identity, original_workflow)
        assert any(row["peer_id"] == "ump-b" and row["reconciled"] and row["tries"] for row in rows), rows
    print({"workflow": identity, "correlation": data["correlation_id"], "workflow_seconds": round(duration(data), 3),
           "branch_seconds": {row["task_id"]: round(duration(row), 3) for row in rows},
           "retries": {row["task_id"]: row["tries"] for row in rows},
           "remote_workflows": {row["task_id"]: row["remote_workflow_id"] for row in rows},
           "transferred_bytes": sum(row["source_reference"]["size_bytes"] + row["result_reference"]["size_bytes"] for row in rows),
           "reconciled": any(row["reconciled"] for row in rows)})


def throughput():
    payloads = [federated_request() for _ in range(3)]

    def execute(payload):
        client = cognitive.client()
        request = client.submit(payload)
        data, _ = cognitive.result(request["request_id"])
        return duration(data)

    start = monotonic()
    with ThreadPoolExecutor(max_workers=len(payloads)) as pool:
        durations = list(pool.map(execute, payloads))
    elapsed = monotonic() - start
    print({"completed": len(durations), "concurrent_seconds": round(elapsed, 3),
           "workflows_per_second": round(len(durations) / elapsed, 3),
           "workflow_durations": [round(item, 3) for item in durations]})


def discover_revoked():
    snap = reader().snapshot()
    assert any(row["id"] == "ump-b" and row["state"] == "REVOKED" for row in snap["peers"])
    assert all(entry["instance_id"] != "ump-b" for entry in snap["catalog"])
    print({"revoked": "ump-b", "catalog_changed": True})


COMMANDS = {"bootstrap": bootstrap, "discover": discover, "baseline": baseline, "sandbox": sandbox, "submit": submit,
            "rotate": lambda fingerprint: operator().call("/peers/ump-a/rotate", method="POST", body={"fingerprint": fingerprint}),
            "partition": partition, "throughput": throughput, "verify": verify, "workflow": lambda request: print(workflow(request)), "revoke-origin": lambda: operator().revoke_peer("ump-a"),
            "revoke-target": lambda: operator().revoke_peer("ump-b"), "discover-revoked": discover_revoked}


if __name__ == "__main__":
    COMMANDS[sys.argv[1]](*sys.argv[2:])
