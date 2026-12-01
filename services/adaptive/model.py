"""Deterministic workflow candidates and cohort analysis for the synthetic reference."""

from hashlib import sha256
import os
from statistics import mean, median, quantiles
from uuid import UUID, uuid5

from services.common import json_bytes, secret
from services.contracts import ContractError, check
from services.distributed.workflows import dag, validate_binding
from services.factory.workers import STATIC_WORKERS
from services.workers.sample import SERVICES, analyze, manifest
from ump.ai import UMPClient

POLICY = "adaptive-synthetic/1"
DATASET = "analysis-holdout-v1"
ENVIRONMENT = os.environ.get("UMP_ADAPTIVE_ENVIRONMENT", "compose-reference")
SOURCES = {
    "observation-a": "sample UMP  document for baseline analysis",
    "observation-b": "a second baseline sample with varied text",
    "observation-c": "une troisième  observation française",
    "holdout-a": "  A   short    input  ",
    "holdout-b": " A reproducible example with enough words to test the classification boundary and report ",
    "holdout-c": (" Los datos sintéticos conservan palabras y espacios. " * 31),
    "holdout-d": "Συνθετικό παράδειγμα με μικτό μήκος τεκμηρίου",
    "holdout-e": " First line\n second line\t third line ",
    "live-a": "  A freshly submitted synthetic source for the promoted document analysis workflow ",
    "live-b": "- ".join(["distinct synthetic regression input"] * 30),
}
HOLDOUT = tuple(name for name in SOURCES if name.startswith("holdout-"))
SERIAL = manifest("adaptive-analyzer", "empty", "analysis", {"source": "text", "gate": "label"})
WORKER = SERIAL, analyze
CATALOGUE = {key: SERVICES[key][0] for key in ("extractor", "analyzer", "classifier", "aggregator")}
CATALOGUE |= {"normalizer": STATIC_WORKERS["normalizer"][0], "adaptive-analyzer": SERIAL}
FINGERPRINT_FIELDS = ("service_id", "service_version", "capability", "input_schema", "output_schema", "dependencies", "idempotency")
ERRORS = {
    "task-timeout": "SERVICE_TIMEOUT", "service-unavailable": "CAPABILITY_UNAVAILABLE",
    "contract-incompatible": "CONTRACT_VALIDATION_ERROR", "contract-invalid": "OUTPUT_VALIDATION_ERROR",
    "artifact-invalid": "ARTIFACT_ERROR", "capability-unavailable": "CAPABILITY_UNAVAILABLE",
    "transport-error": "TRANSPORT_ERROR", "workflow-deadline": "RESOURCE_EXHAUSTED",
    "approval-denied": "POLICY_REJECTION", "dependency-failed": "DEPENDENCY_FAILURE",
}


def fingerprint(value):
    return sha256(json_bytes(value)).hexdigest()


def uid(parent, name):
    return uuid5(UUID(str(parent)), name)


def runtime_client():
    return UMPClient(secret("experiment/token"))


def blueprint(revision):
    parallel = revision == 2
    return {
        "revision": revision, "policy": POLICY, "environment": ENVIRONMENT, "permissions": [],
        "tasks": [
            {"id": "extract", "service": "extractor", "requires": {}},
            {"id": "normalize", "service": "normalizer", "requires": {"source": "extract"}},
            {"id": "classify", "service": "classifier", "requires": {"source": "normalize"}},
            {"id": "analyze", "service": "analyzer" if parallel else "adaptive-analyzer",
             "requires": {"source": "normalize"} if parallel else {"source": "normalize", "gate": "classify"}},
            {"id": "report", "service": "aggregator", "requires": {"analysis": "analyze", "label": "classify"}},
        ],
    }


def equivalent(baseline, candidate):
    """Only the catalogued synthetic barrier-removal transform is structurally eligible."""
    return baseline == blueprint(1) and candidate == blueprint(2)


def binding(client, service):
    approved = CATALOGUE[service]
    current = client.capability(approved["capability"], service=service, version=approved["service_version"])
    if not current or any(current.get(key) != approved[key] for key in FINGERPRINT_FIELDS):
        raise ContractError("Missing or incompatible exact service binding")
    return {key: current[key] for key in FINGERPRINT_FIELDS} | {"image_digest": current.get("image_digest")}


def definition(client, workflow_id, fixture, plan, timeout=36):
    if plan not in (blueprint(1), blueprint(2)):
        raise ContractError("Blueprint is outside the independently approved fixture policy")
    tasks = []
    sources = {}
    for step in plan["tasks"]:
        task_id = step["id"]
        pinned = binding(client, step["service"])
        spec = {
            "task_id": task_id, "capability": pinned["capability"], "target_service": pinned["service_id"],
            "service_version": pinned["service_version"], "dependencies": step["requires"],
            "payload": {"text": SOURCES[fixture]} if task_id == "extract" else {}, "timeout_seconds": 5,
            "max_attempts": 1,
        }
        validate_binding(spec, pinned, sources)
        sources[task_id] = pinned
        tasks.append(spec)
    correlation = uid(workflow_id, "correlation")
    workflow = {"workflow_id": str(workflow_id), "correlation_id": str(correlation), "timeout_seconds": timeout,
                "trace_context": {"traceparent": f"00-{correlation.hex}-{uid(workflow_id, 'span').hex[:16]}-01"},
                "tasks": tasks}
    dag(workflow)
    return workflow, sources


def choose(eligible, profiles, *, min_samples=3):
    """Score only identities the independent caller has already authorized."""
    ranked = []
    for identity in sorted(eligible):
        profile = profiles.get(identity)
        if profile and profile["samples"] >= min_samples and profile["success_rate"] >= 0.99 and profile["median_ms"]:
            # Dimensionless terms: success in [0,1], latency relative to a 1s reference.
            score = 0.8 * profile["success_rate"] + 0.2 / (1 + profile["median_ms"] / 1000)
            ranked.append((-score, identity))
    return min(ranked)[1] if ranked else next(iter(sorted(eligible)), None)


def profile(samples):
    timings = [item["execution_ms"] for item in samples if item.get("execution_ms") is not None and item["status"] == "COMPLETED"]
    queues = [item["queue_ms"] for item in samples if item.get("queue_ms") is not None]
    successes = sum(item["status"] == "COMPLETED" for item in samples)
    count = len(samples)
    result = {
        "samples": count, "success_rate": round(successes / count, 4) if count else 0.0,
        "confidence": "observed" if count >= 20 else "limited" if count >= 3 else "insufficient",
        "mean_ms": round(mean(timings), 2) if timings else None, "median_ms": median(timings) if timings else None,
        "p95_ms": round(quantiles(timings, n=100, method="inclusive")[94], 2) if len(timings) >= 5 else None,
        "queue_median_ms": median(queues) if queues else None,
        "failure_rate": round(1 - successes / count, 4) if count else None,
        "retries": sum((item.get("attempt") or 1) > 1 for item in samples),
        "resources": {"cpu": None, "memory": None, "storage": None, "network": None},
        "cost": {"estimated": None, "actual": None},
    }
    if len(timings) >= 100:
        result["p99_ms"] = round(quantiles(timings, n=100, method="inclusive")[98], 2)
    return result


def failure_class(code):
    return ERRORS.get(code, "UNKNOWN_ERROR")


def oracle(fixture):
    text = " ".join(SOURCES[fixture].split())
    words = text.split()
    return {"words": len(words), "characters": len(text), "category": "short" if len(words) < 10 else "long"}


def event_record(kind, subject, identity):
    result = {"message_id": str(identity), "subject_id": str(subject), "event": kind}
    check("adaptive-event", result)
    return result


def cache_enabled():
    return os.environ.get("UMP_ADAPTIVE_FIXTURE_CACHE") == "1"


def verified_report(client, artifact, fixture):
    from ump.ai import ClientError

    if artifact["output_schema"] != CATALOGUE["aggregator"]["output_schema"]:
        return False
    try:
        return client.artifact(artifact) == oracle(fixture)
    except ClientError as exc:
        if exc.status in {404, 409, 410}:
            return False
        raise
