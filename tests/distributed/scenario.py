"""Container-side actions for restart and fault-injection scenarios."""

import json
import sys

from examples.distributed_demo import definition, expect, register, result, runtime, status, submit, task, terminal, wait_for
from services.distributed.auth import artifacts
from services.distributed.wire import digest


def create(payload, timeout="25", workflow_timeout="60"):
    doc = definition([task("echo", "echo", payload={"text": payload}, timeout=int(timeout))],
                     timeout=int(workflow_timeout))
    if payload in {"await-corruption", "restart-first"}:
        doc["tasks"][0]["payload"]["text"] = f"{payload}:{doc['workflow_id']}"
    if payload == "await-corruption":
        doc["tasks"].append(task("analyze", "analyzer", dependencies={"source": "echo"}))
    print(submit(doc))


def state(workflow_id, expected, task_id="echo"):
    wait_for(lambda: status(workflow_id)["tasks"][task_id]["state"] == expected, seconds=35)


def completed(workflow_id, text, attempt_count="1"):
    workflow = terminal(workflow_id)
    assert workflow["status"] == "COMPLETED", workflow
    assert len(workflow["attempts"]) == int(attempt_count), workflow
    assert result(workflow["tasks"]["echo"]["artifact"]) == {"text": text}
    print("Recovered completed workflow", workflow_id)


def expired(workflow_id):
    workflow = terminal(workflow_id)
    assert workflow["status"] == "FAILED", workflow
    assert workflow["tasks"]["echo"]["state"] == "CANCELLED", workflow


def wait_artifact(workflow_id):
    path = f"/objects/{status(workflow_id)['tasks']['echo']['execution_id']}"
    wait_for(lambda: artifacts(path)[0] == 200)
    ref = expect(*artifacts(path), 200)
    code, data = artifacts(path + "/data")
    assert code == 200 and len(data) == ref["size_bytes"] and digest(data) == ref["checksum_sha256"]
    assert json.loads(data) == {"text": f"await-corruption:{workflow_id}"}
    current = status(workflow_id)
    assert current["status"] == "RUNNING" and current["tasks"]["analyze"]["execution_id"] is None
    print(ref["artifact_id"])


def corrupt_bytes(artifact_id):
    assert artifacts(f"/objects/{artifact_id}/data")[0] == 409
    print("Artifact Store rejected the corrupted bytes")


def corrupt_rejected(workflow_id):
    workflow = terminal(workflow_id)
    assert workflow["status"] == "FAILED", workflow
    producer = workflow["tasks"]["echo"]
    dependent = workflow["tasks"]["analyze"]
    assert producer["error"]["code"] == "invalid-artifact" and producer["artifact"] is None, workflow
    assert dependent["state"] == "CANCELLED" and dependent["execution_id"] is None, workflow
    assert [attempt["task_id"] for attempt in workflow["attempts"]] == ["echo"], workflow
    print("Corruption rejected before the dependent task was admitted")


def delete(workflow_id):
    ref = status(workflow_id)["tasks"]["echo"]["artifact"]
    path = f"/objects/{ref['artifact_id']}"
    expect(*artifacts(path, method="DELETE"), 202)
    assert artifacts(path)[0] == 404
    print(ref["artifact_id"])


def short_capability_timeout():
    print(submit(definition([task("echo", "not-yet-available", payload={"text": "x"})], timeout=3)))


if __name__ == "__main__":
    actions = {"create": create, "register": register, "state": state, "completed": completed, "expired": expired,
               "wait-artifact": wait_artifact, "corrupt-bytes": corrupt_bytes,
               "corrupt-rejected": corrupt_rejected, "delete": delete,
               "status": lambda identity: print(json.dumps(status(identity))), "capability-timeout": short_capability_timeout}
    actions[sys.argv[1]](*sys.argv[2:])
