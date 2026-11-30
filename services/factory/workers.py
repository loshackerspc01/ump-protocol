"""Trusted static services surrounding the dynamically provisioned worker."""

from ump.text import normalize

from services.workers.sample import manifest
from .design import REPORT, STATISTICS


def normalize_artifact(payload, refs, attempt):
    return normalize(refs["source"])


def report(payload, refs, attempt):
    stats = refs["statistics"]
    return stats | {"report": f'{stats["words"]} words in {stats["characters"]} characters'}


STATIC_WORKERS = {
    "normalizer": (manifest("normalizer", "empty", "text", {"source": "text"})
                   | {"capability": "sample.normalize-text"}, normalize_artifact),
    "report-generator": (manifest("report-generator", "empty", "summary", {})
                         | {"output_schema": REPORT, "dependencies": {"statistics": STATISTICS}}, report),
}
