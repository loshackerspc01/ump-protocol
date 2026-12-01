"""Static Runtime capability joining independently validated statistics and classification."""

from .planning import REPORTER


def report(payload, refs, attempt):
    return refs["statistics"] | refs["label"]


WORKER = REPORTER, report
