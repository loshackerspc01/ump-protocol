"""The authenticated client for the two independent human operator authorities."""

import json
import sys

from services.common import secret
from services.contracts import check
from services.distributed.auth import call
from .design import MANAGED, VERSIONS
from .oci import path


def invoke(actor, route, body=None):
    host = {"policy": "factory-policy", "controller": "deployment-controller"}[actor]
    status, data = call(host, route, method="POST", token=secret(f"operators/{actor}"), body=body, timeout=35)
    result = json.loads(data)
    if status != 200:
        raise SystemExit(f"HTTP {status}: {result.get('detail', 'Operation rejected')}")
    return result


def main():
    action, request_id, *args = sys.argv[1:]
    check("uuid", request_id)
    root = f"/deployments/{request_id}/"
    if action in {"approve", "deny"}:
        if len(args) != 1:
            raise SystemExit("Review requires an explicit OCI manifest digest")
        path(args[0])
        print(json.dumps(invoke("policy", f"/approvals/{request_id}", {
            "image_digest": args[0], "grant": action == "approve",
        })))
    elif action == "claim":
        claim = invoke("controller", root + "claim")
        service = claim["manifest"]["service_id"]
        if service not in MANAGED or service != VERSIONS.get(claim["manifest"]["service_version"]):
            raise SystemExit("Unknown trusted deployment slot")
        path(claim["config_digest"])
        path(claim["image_digest"])
        print(service, claim["config_digest"], claim["image_digest"], claim["state"], claim["container_id"] or "-")
    elif action == "confirm":
        print(json.dumps(invoke("controller", root + "confirm", json.load(sys.stdin)[0])))
    elif action in {"revoke", "rollback", "quarantine", "retire"}:
        result = invoke("controller", root + action)
        if result["manifest"]["service_id"] not in MANAGED:
            raise SystemExit("Unknown trusted deployment slot")
        print(result["manifest"]["service_id"])
    elif action == "config":
        print(json.load(sys.stdin)["config_digest"])
    else:
        raise SystemExit("Unknown operator action")


if __name__ == "__main__":
    main()
