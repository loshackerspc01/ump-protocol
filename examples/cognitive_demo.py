"""Run scoped cognitive demonstrations from the Compose tools container."""

import argparse
from hashlib import sha256
import json
from time import monotonic, sleep
from uuid import uuid4

from examples.distributed_demo import expect, register
from examples.factory_demo import bootstrap as factory_bootstrap
from services.cognitive.planning import REPORTER
from services.common import secret
from services.distributed.auth import call
from ump.ai import ClientError, CognitiveClient

PROMPT = "Analiza el documento proporcionado, extrae la información relevante, clasifica los datos, genera estadísticas y prepara un informe final."
TEXT = "  UMP  comparte resultados verificables. El informe de análisis contiene estadísticas reproducibles."
QUERY = "document analysis statistics report"
TERMINAL = {"COMPLETED", "PARTIALLY_COMPLETED", "FAILED", "CANCELLED", "EXPIRED"}


def client(tenant="tenant-a.client"):
    return CognitiveClient(json.loads(secret("cognitive-test/clients.json"))[tenant])


def bootstrap(factory=False):
    register("extractor", "analyzer", "classifier", "aggregator")
    if factory:
        factory_bootstrap()
        expect(*call("registry", "/distributed/manifests", method="POST", token=secret("registration/token"), body=REPORTER), 200)


def request(**fields):
    return {"request_id": str(uuid4()), "session_id": str(uuid4()), "user_input": PROMPT,
            "document_text": TEXT} | fields


def wait(request_id, accept=TERMINAL, *, seconds=160):
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        status = client().status(request_id)
        if status["state"] in accept:
            if status["state"] not in TERMINAL or status["state"] == "COMPLETED" or accept != TERMINAL:
                return status
            raise AssertionError(f"Unexpected terminal state: {status}")
        if status["state"] in TERMINAL:
            raise AssertionError(f"Ended before requested state: {status}")
        sleep(0.3)
    raise TimeoutError(f"Status remained {status['state']}: {status['response']}, approval={status['approval']}")


def result(request_id):
    data = wait(request_id)
    assert data["evaluation"]["result_status"] == "SUCCESS", data
    assert all(data["evaluation"]["acceptance_criteria_results"].values()), data
    oracle = " ".join(TEXT.split())
    report = data["response"]["report"]
    assert report["words"] == len(oracle.split()) and report["characters"] == len(oracle), report
    assert data["response"]["references"][0]["content_hash"] == sha256(TEXT.encode()).hexdigest(), data["response"]
    events = client().events(request_id)["events"]
    names = [event["envelope"]["message_type"] for event in events]
    assert len({event["envelope"]["message_id"] for event in events}) == len(events)
    for required in ("cognitive.plan_validated", "cognitive.execution_started", "cognitive.evaluation_completed", "cognitive.completed"):
        assert required in names, events
    assert all(event["envelope"]["correlation_id"] == data["correlation_id"] for event in events)
    return data, names


def ingest():
    source = {"document_id": str(uuid4()), "title": "Sintético", "content": TEXT, "consent": True,
              "sensitivity": "private", "retention_hours": 12}
    client().call("/knowledge/documents", method="POST", body=source)
    return source


def detailed(document_id, session=None):
    payload = request(document_id=document_id, knowledge_query=QUERY, analysis_depth="detailed",
                      allow_provision=True, retain_experience=True)
    del payload["document_text"]
    if session:
        payload["session_id"] = session
    response = client().submit(payload)
    assert client().submit(payload)["request_id"] == response["request_id"]
    return response["request_id"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["bootstrap", "ingest", "submit", "waiting", "approval", "baseline", "result", "reuse", "reflect", "replanned", "recovered", "real"])
    parser.add_argument("args", nargs="*")
    options = parser.parse_args()
    args = options.args
    if options.command == "bootstrap":
        bootstrap(bool(args))
    elif options.command == "ingest":
        print(ingest()["document_id"])
    elif options.command == "submit":
        print(detailed(*args))
    elif options.command == "waiting":
        row = wait(args[0], {"WAITING_CAPABILITY", "WAITING_APPROVAL"}, seconds=45)
        deadline = monotonic() + 30
        while not row["approval"] and monotonic() < deadline:
            sleep(0.3)
            row = client().status(args[0])
        print(row["approval"]["request_id"])
    elif options.command == "approval":
        row = wait(args[0], {"WAITING_APPROVAL"}, seconds=30)
        assert row["approval"]["validated"] and row["approval"]["granted"] is None, row
        assert row["plan"]["workflow"]["workflow_id"] == args[1], row
        print(json.dumps(row["approval"], sort_keys=True))
    elif options.command == "baseline":
        print(wait(args[0], {"WAITING_CAPABILITY", "WAITING_APPROVAL"})["plan"]["workflow"]["workflow_id"])
    elif options.command == "result":
        row, names = result(args[0])
        ref = row["response"]["artifacts"]["report"]
        assert "cognitive.waiting_approval" in names
        assert client().call(f"/cognitive/requests/{args[0]}/artifacts/report") == row["response"]["report"]
        try:
            client("tenant-b.client").call(f"/cognitive/requests/{args[0]}/artifacts/report")
        except ClientError as exc:
            assert exc.status == 404
        else:
            raise AssertionError("Artifact read crossed owner boundary")
        print(json.dumps({"workflow_id": row["evaluation"]["workflow_id"], "criteria": row["evaluation"]["acceptance_criteria_results"],
                          "report": row["response"]["report"], "artifact_id": ref["artifact_id"], "events": names}))
    elif options.command == "reuse":
        first = client().status(args[0])
        other, names = result(detailed(args[1], first["session_id"]))
        assert other["reused"] and "procedure.reused" in names and "cognitive.waiting_capability" not in names, other
        assert other["response"]["report"] == first["response"]["report"]
        assert other["plan"]["workflow"]["tasks"][2]["target_service"] == "stats-v1"
        session = client().call(f"/cognitive/sessions/{first['session_id']}")
        assert {row["request_id"] for row in session["requests"]} == {args[0], other["request_id"]}
        print(json.dumps({"reused": other["reused"], "workflow_id": other["evaluation"]["workflow_id"], "events": names}))
    elif options.command == "reflect":
        print(client().submit(request(resource_budget={
            "model_calls": 1, "input_tokens": 0, "output_tokens": 0, "workflows": 2, "replans": 1,
            "tasks": 4, "rag_queries": 0, "cost_micros": 0, "seconds": 85,
        }))["request_id"])
    elif options.command == "replanned":
        deadline = monotonic() + 40
        while monotonic() < deadline:
            row = client().status(args[0])
            if row["state"] in TERMINAL:
                raise AssertionError(row)
            if row["meter"]["replans"] == 1:
                print(row["evaluation"]["workflow_id"])
                break
            sleep(0.15)
        else:
            raise AssertionError("Transient Runtime failure did not request a replan")
    elif options.command == "recovered":
        row, names = result(args[0])
        assert row["evaluation"]["workflow_id"] != args[1] and row["plan"]["plan_version"] == 2
        assert row["meter"]["replans"] == 1 and row["meter"]["workflows"] == 2 and len(row["objective"]["evaluation_history"]) == 2
        assert names.count("cognitive.replanning_requested") == 1 and names.count("cognitive.evaluation_completed") == 2
        print(json.dumps({"workflow_before_replan": args[1], "workflow_after_replan": row["evaluation"]["workflow_id"],
                          "criteria": row["evaluation"]["acceptance_criteria_results"], "meter": row["meter"]}))
    elif options.command == "real":
        data, _ = result(client().submit(request(provider="ollama", allow_fallback=False))["request_id"])
        model = data["model"]
        assert model["provider"] == "ollama" and not model["fallback"] and model["input_tokens"] > 0 and model["output_tokens"] > 0, data
        print(json.dumps({"model": model, "workflow_id": data["evaluation"]["workflow_id"], "meter": data["meter"]}))


if __name__ == "__main__":
    main()
