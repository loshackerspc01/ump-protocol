"""Register trusted sample manifests, submit workflows, and verify JSON artifacts."""

import argparse
import json
from time import monotonic, sleep
from uuid import uuid4

from services.common import secret
from services.distributed.auth import artifacts, call, client_token
from services.distributed.wire import digest
from services.workers.sample import SERVICES

BASE = "/distributed"
TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}


def task(name, service, *, payload=None, dependencies=None, timeout=15, attempts=2):
    return {"task_id": name, "capability": f"sample.{service}", "payload": payload or {},
            "dependencies": dependencies or {}, "timeout_seconds": timeout, "max_attempts": attempts}


def definition(tasks, *, timeout=60):
    return {"workflow_id": str(uuid4()), "correlation_id": str(uuid4()), "timeout_seconds": timeout,
            "trace_context": {"traceparent": "00-" + uuid4().hex + "-" + uuid4().hex[:16] + "-01"}, "tasks": tasks}


def diamond():
    return definition([
        task("extract", "extractor", payload={"text": " UMP   shares verified results "}),
        task("analyze", "analyzer", dependencies={"source": "extract"}),
        task("classify", "classifier", dependencies={"source": "extract"}),
        task("aggregate", "aggregator", dependencies={"analysis": "analyze", "label": "classify"}),
    ])


def expect(code, data, expected):
    if code != expected:
        raise RuntimeError(f"Expected HTTP {expected}, got {code}: {data[:512].decode(errors='replace')}")
    return json.loads(data)


def register(*names):
    for name in names:
        code, data = call("registry", BASE + "/manifests", token=secret("registration/token"),
                          method="POST", body=SERVICES[name][0])
        expect(code, data, 200)


def runtime(path, *, token=None, **kwargs):
    return call("runtime", BASE + path, token=token or client_token(), **kwargs)


def submit(document):
    return expect(*runtime("/workflows", method="POST", body=document), 202)["workflow_id"]


def status(workflow_id):
    return expect(*runtime(f"/workflows/{workflow_id}"), 200)


def wait_for(fn, *, seconds=50):
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        value = fn()
        if value:
            return value
        sleep(0.15)
    raise TimeoutError("Condition did not become true")


def terminal(workflow_id):
    def finished():
        state = status(workflow_id)
        return state if state["status"] in TERMINAL else None
    return wait_for(finished)


def result(ref):
    code, data = artifacts(f"/objects/{ref['artifact_id']}/data")
    value = expect(code, data, 200)
    if len(data) != ref["size_bytes"] or digest(data) != ref["checksum_sha256"]:
        raise ValueError("Artifact integrity check failed")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["demo", "register", "submit", "status", "result"])
    parser.add_argument("value", nargs="?")
    args = parser.parse_args()
    if args.command == "register":
        register(*(args.value.split(",") if args.value else ("extractor", "analyzer", "classifier", "aggregator")))
    elif args.command == "submit":
        print(submit(diamond()))
    elif args.command == "status":
        print(json.dumps(status(args.value), indent=2))
    elif args.command == "result":
        print(json.dumps(result(status(args.value)["tasks"]["aggregate"]["artifact"]), indent=2))
    else:
        register("extractor", "analyzer", "classifier", "aggregator")
        workflow_id = submit(diamond())
        state = terminal(workflow_id)
        if state["status"] != "COMPLETED":
            raise RuntimeError(f"Workflow {workflow_id} ended in {state['status']}")
        artifact = state["tasks"]["aggregate"]["artifact"]
        print(json.dumps({"workflow_id": workflow_id, "result": result(artifact),
                          "checksum_sha256": artifact["checksum_sha256"]}, indent=2))


if __name__ == "__main__":
    main()
