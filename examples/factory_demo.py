"""CLI for the trusted factory demonstration and its persistent evidence."""

import json
import sys

from examples.distributed_demo import definition, expect, register, result, submit, task, terminal, wait_for
from services.common import secret
from services.distributed.auth import call, client_token
from services.factory.design import VERSIONS
from services.factory.workers import STATIC_WORKERS


def factory(route, **kwargs):
    return call("factory", route, token=client_token(), **kwargs)


def bootstrap():
    register("extractor", "analyzer")
    for manifest, _ in STATIC_WORKERS.values():
        expect(*call("registry", "/distributed/manifests", method="POST", token=secret("registration/token"), body=manifest), 200)


def workflow(version=None):
    stats = task("statistics", "statistics", dependencies={"source": "normalize"}, timeout=25)
    stats["capability"] = "factory.statistics"
    if version:
        stats |= {"target_service": VERSIONS[version], "service_version": version}
    return definition([
        task("extract", "extractor", payload={"text": "  UMP   shares verified results  "}),
        task("normalize", "normalize-text", dependencies={"source": "extract"}),
        stats,
        task("report", "report-generator", dependencies={"statistics": "statistics"}),
    ], timeout=300)


def pending(workflow_id):
    def request():
        code, data = factory(f"/waiting/{workflow_id}/statistics")
        if code == 404:
            return None
        request_id = expect(code, data, 200)["request_id"]
        details = inspect(request_id)
        return request_id if details["state"] in {"PROVISIONING", "AVAILABLE"} and "candidate" in details else None
    return wait_for(request, seconds=45)


def inspect(request_id):
    return expect(*factory(f"/requests/{request_id}"), 200)


def done(workflow_id, expected_version=None):
    state = terminal(workflow_id)
    if state["status"] != "COMPLETED":
        raise RuntimeError(f"Workflow ended with {state['status']}: {state['tasks']['statistics']['error']}")
    stats = state["tasks"]["statistics"]
    report = result(state["tasks"]["report"]["artifact"])
    if report != {"words": 4, "characters": 27, "mean_word_length_hundredths": 600,
                  "report": "4 words in 27 characters"}:
        raise ValueError("Artifact report differs from the independent expected result")
    if expected_version and stats["binding"]["service_version"] != expected_version:
        raise ValueError("Unexpected pinned service version")
    if not stats["binding"].get("image_digest"):
        raise ValueError("The workload did not use an authorized OCI digest")
    return {"workflow_id": workflow_id, "version": stats["binding"]["service_version"],
            "image_digest": stats["binding"]["image_digest"], "report": report}


def main():
    action, *args = sys.argv[1:]
    if action == "bootstrap":
        bootstrap()
    elif action == "submit":
        print(submit(workflow(args[0] if args else None)))
    elif action == "waiting":
        print(pending(*args))
    elif action == "show":
        print(json.dumps(inspect(*args), indent=2))
    elif action == "field":
        request_id, section, key = args
        print(inspect(request_id)[section][key])
    elif action == "result":
        print(json.dumps(done(*args)))
    else:
        raise SystemExit("Unknown demonstration command")


if __name__ == "__main__":
    main()
