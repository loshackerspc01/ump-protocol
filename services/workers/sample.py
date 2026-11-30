"""Four independent sample capabilities and an operator-registered extension."""

from time import sleep

from ump.text import normalize

BASE = "https://github.com/loshackerspc01/ump-protocol/spec/0.2/"


def schema(name):
    return f"{BASE}sample-{name}.json"


def manifest(service, input_name, output_name, dependencies):
    return {
        "protocol_version": "0.2", "service_id": service, "service_version": "0.2.0",
        "capability": "sample." + service, "input_schema": schema(input_name), "output_schema": schema(output_name),
        "dependencies": {name: schema(contract) for name, contract in dependencies.items()},
        "idempotency": "pure",
    }


def extract(payload, refs, attempt):
    return normalize(payload)


def analyze(payload, refs, attempt):
    # A small deterministic delay models independent work and exposes overlap in the demo.
    sleep(0.8)
    text = refs["source"]["text"]
    return {"words": len(text.split()), "characters": len(text)}


def classify(payload, refs, attempt):
    sleep(0.8)
    return {"category": "short" if len(refs["source"]["text"].split()) < 10 else "long"}


def aggregate(payload, refs, attempt):
    return refs["analysis"] | refs["label"]


def echo(payload, refs, attempt):
    return payload


SERVICES = {
    "extractor": (manifest("extractor", "text", "text", {}), extract),
    "analyzer": (manifest("analyzer", "empty", "analysis", {"source": "text"}), analyze),
    "classifier": (manifest("classifier", "empty", "label", {"source": "text"}), classify),
    "aggregator": (manifest("aggregator", "empty", "summary", {"analysis": "analysis", "label": "label"}), aggregate),
    "echo": (manifest("echo", "text", "text", {}), echo),
}
