"""Reproducible adaptive trial using synthetic data and explicit operator decisions."""

import argparse
import json
from time import monotonic, sleep
from uuid import uuid4

from examples.cognitive_demo import client as cognitive, request as cognitive_request, result as cognitive_result
from examples.factory_demo import bootstrap as factory_bootstrap
from examples.distributed_demo import expect, register
from services.adaptive import model
from services.common import secret
from services.distributed.auth import call
from ump.adaptive import AdaptiveClient
from ump.ai import ClientError, UMPClient

OWNER = "tenant-a.client"
OTHER = "tenant-b.client"


def client(owner=OWNER):
    return AdaptiveClient(json.loads(secret("adaptive-test/clients.json"))[owner])


def decision(action, proposal, experiment, evidence, reason, *, credential=None):
    default = json.loads(secret("adaptive-test/operators.json"))["adaptive-operator"]
    return AdaptiveClient(credential or default, host="adaptive-policy").call(
        f"/optimizations/{proposal}/{action}", method="POST",
        body={"experiment_id": experiment, "evidence_digest": evidence, "revision": 2, "reason": reason})


def denied(status, operation, *args, **kwargs):
    try:
        operation(*args, **kwargs)
    except ClientError as exc:
        assert exc.status == status, (exc.status, status)
    else:
        raise AssertionError(f"Expected HTTP {status}")


def wait(operation, predicate, seconds=80):
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        result = operation()
        if predicate(result):
            return result
        sleep(0.3)
    raise TimeoutError(f"Unexpected final result: {result}")


def run(fixture, *, reuse=False):
    identity = str(uuid4())
    request = {"run_id": identity, "fixture": fixture, "reuse_artifact": reuse}
    c = client()
    response = c.call("/runs", method="POST", body=request)
    assert c.call("/runs", method="POST", body=request)["run_id"] == response["run_id"]
    denied(404, client(OTHER).call, f"/runs/{identity}")
    denied(409, c.call, "/runs", method="POST", body=request | {"reuse_artifact": not reuse})
    return wait(lambda: c.call(f"/runs/{identity}"), lambda row: row["outcome"] in {"COMPLETED", "FAILED"})


def native():
    runtime = UMPClient(secret("identity/http"))
    ids = []
    for fixture in model.HOLDOUT[:3]:
        identifier = uuid4()
        workflow, _ = model.definition(runtime, identifier, fixture, model.blueprint(1))
        reference = runtime.submit(workflow)
        snapshot = wait(lambda: runtime.status(reference), lambda row: row["status"] != "RUNNING")
        assert snapshot["status"] == "COMPLETED", snapshot
        assert model.verified_report(runtime, snapshot["tasks"]["report"]["artifact"], fixture)
        ids.append(reference)
    print(",".join(ids))


def baseline():
    c = client()
    denied(409, c.call, "/recommendations", method="POST")
    for fixture in ["observation-a", "observation-b", "observation-c"]:
        row = run(fixture)
        assert row["outcome"] == "COMPLETED" and row["revision"] == 1
    evidence = c.call("/experiences")["experiences"]
    assert len(evidence) == 3 and all(row["duration_ms"] > 0 for row in evidence)
    assert client(OTHER).call("/experiences")["experiences"] == []
    recommendation = c.call("/recommendations", method="POST")
    assert c.call("/recommendations", method="POST")["recommendation_id"] == recommendation["recommendation_id"]
    print(recommendation["recommendation_id"])


def experiment(proposal, identity=None, *, pairs=3, threshold=10, deadline=135):
    c = client()
    spec = {"experiment_id": identity or str(uuid4()), "proposal_id": proposal, "dataset": model.DATASET,
            "pairs": pairs, "deadline_seconds": deadline, "max_workflows": 6, "min_improvement_percent": threshold}
    denied(422, c.call, "/experiments", method="POST", body=spec | {"pairs": 4})
    denied(404, client(OTHER).call, "/experiments", method="POST", body=spec)
    record = c.call("/experiments", method="POST", body=spec)
    assert c.call("/experiments", method="POST", body=spec)["experiment_id"] == record["experiment_id"]
    return record["experiment_id"]


def evaluated(experiment_id, expect_result):
    c = client()
    record = wait(lambda: c.call(f"/experiments/{experiment_id}"), lambda result: bool(result["evaluation"]), seconds=145)
    report = record["evaluation"]["report"]
    if report["result"] != expect_result:
        print(f"Adaptive holdout expected {expect_result}, observed {report['result']}, "
              f"baseline_ms={report['baseline']['median_ms']}, candidate_ms={report['candidate']['median_ms']}, "
              f"improvement_percent={report['candidate']['improvement_percent_measured']}", flush=True)
    assert report["result"] == expect_result, record
    assert len({row["id"] for row in record["runs"]}) == 6, record
    assert report["samples"] == 6 and report["candidate"]["cost"]["actual"] is None, report
    return record["evaluation"]


def promote(proposal, experiment_id):
    evidence = evaluated(experiment_id, "PASS")
    digest = evidence["evidence_digest"]
    denied(401, decision, "promote", proposal, experiment_id, digest, "benchmark-qualified",
           credential=client()._token)
    denied(409, decision, "promote", proposal, experiment_id, "ab" * 32, "benchmark-qualified")
    assert decision("promote", proposal, experiment_id, digest, "benchmark-qualified")["revision"] == 2
    assert decision("promote", proposal, experiment_id, digest, "benchmark-qualified")["idempotent"]
    print(json.dumps(evidence))


def exercise():
    c = client()
    row = run("live-a")
    assert row["revision"] == 2 and row["outcome"] == "COMPLETED" and row["recomputed"]
    assert c.call(f"/runs/{row['run_id']}/report")["report"] == model.oracle("live-a")
    cached = run("live-a", reuse=True)
    assert not cached["recomputed"] and cached["workflow_id"] == row["workflow_id"] and not cached["measured"]
    assert c.call(f"/runs/{cached['run_id']}/report")["report"] == model.oracle("live-a")
    denied(404, client(OTHER).call, f"/runs/{cached['run_id']}/report")
    profiles = c.call("/performance")["profiles"]
    assert any(profile["service_id"] == "analyzer" and profile["samples"] >= 3 for profile in profiles), profiles
    assert any(profile["confidence"] == "insufficient" for profile in profiles), profiles
    print(json.dumps({"promoted_reuse_revision": row["revision"], "verified_cache_hit": cached["workflow_id"]}))


def regression():
    c = client()
    row = run("live-b")
    assert row["revision"] == 2 and row["outcome"] == "FAILED", row
    assert c.call("/procedures")["procedures"][0]["status"] == "SUSPENDED"
    denied(409, c.call, "/runs", method="POST", body={"run_id": str(uuid4()), "fixture": "live-b"})
    patterns = c.call("/performance")["failure_patterns"]
    assert any(item["type"] == "SERVICE_TIMEOUT" and item["service_id"] == "analyzer" for item in patterns), patterns
    events = c.call("/events?limit=50")["events"]
    kinds = {event["event"] for event in events}
    assert "regression.detected" in kinds and "artifact.reused" in kinds, kinds
    print(json.dumps({"regression_workflow": row["workflow_id"], "failure_patterns": patterns}))


def rollback(proposal, experiment_id):
    c = client()
    digest = evaluated(experiment_id, "PASS")["evidence_digest"]
    response = decision("rollback", proposal, experiment_id, digest, "controlled-regression")
    assert response["revision"] == 1 and response["regression_workflow"]
    denied(409, decision, "promote", proposal, experiment_id, digest, "revoked")
    recovered = run("live-a", reuse=True)
    assert recovered["revision"] == 1 and recovered["recomputed"] and recovered["outcome"] == "COMPLETED"
    procedure = c.call("/procedures")["procedures"][0]
    history = c.call(f"/procedures/{procedure['procedure_id']}/versions")
    assert [item["action"] for item in history["history"]] == ["PROMOTED", "ROLLED_BACK"]
    print(json.dumps({"rollback": response, "restored_workflow": recovered["workflow_id"], "recomputed": recovered["recomputed"]}))


def cognition():
    c = cognitive()
    request = cognitive_request(retain_experience=True)
    result, _ = cognitive_result(c.submit(request)["request_id"])
    records = client().call("/experiences?source=cognitive")["experiences"]
    ref = next(row for row in records if row["workflow_id"] == result["evaluation"]["workflow_id"])
    assert ref["result_evaluation"]["correct"] and "document_text" not in ref
    assert not client(OTHER).call("/experiences?source=cognitive")["experiences"]
    c.call(f"/memory/{ref['experience_id']}", method="DELETE")
    assert not client().call("/experiences?source=cognitive")["experiences"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command")
    parser.add_argument("args", nargs="*")
    options = parser.parse_args()
    args = options.args
    match options.command:
        case "bootstrap":
            register("extractor", "analyzer", "classifier", "aggregator")
            factory_bootstrap()
            expect(*call("registry", "/distributed/manifests", token=secret("registration/token"),
                         method="POST", body=model.SERIAL), 200)
        case "native":
            native()
        case "baseline":
            baseline()
        case "experiment":
            print(experiment(*args))
        case "cancel":
            identifier = experiment(args[0])
            denied(404, client(OTHER).call, f"/experiments/{identifier}/cancel", method="POST")
            assert client().call(f"/experiments/{identifier}/cancel", method="POST")["state"] == "CANCELLED"
            wait(lambda: client().call(f"/experiments/{identifier}"),
                 lambda row: all(run["outcome"] in {"CANCELLED", "COMPLETED", "FAILED"} for run in row["runs"]))
        case "promote":
            promote(*args)
        case "exercise":
            exercise()
        case "regression":
            regression()
        case "rollback":
            rollback(*args)
        case "cognition":
            cognition()
        case "reject":
            evidence = evaluated(args[1], "REJECTED")
            denied(409, decision, "promote", args[0], args[1], evidence["evidence_digest"], "rejected")
            patterns = client().call("/performance")["failure_patterns"]
            assert any(item["type"] == "SERVICE_TIMEOUT" and item["recurrent"] for item in patterns)
            print(json.dumps({"degraded_result": evidence["report"]["result"], "criteria": evidence["report"]["criteria"],
                              "baseline": evidence["report"]["baseline"], "candidate": evidence["report"]["candidate"]}))
        case "check-prerequisites":
            denied(409, decision, "promote", args[0], str(uuid4()), "ab" * 32, "missing-evaluation")
        case _:
            parser.error("Unknown command")


if __name__ == "__main__":
    main()
