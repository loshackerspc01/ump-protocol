import json
import unittest

import readiness


COMMIT = "1" * 40
DIGEST = "f" * 64


def complete_evidence():
    return {
        "version": 1, "commit": COMMIT, "artifact_manifest_sha256": DIGEST,
        "ci": {"commit": COMMIT, "run": "https://github.com/loshackerspc01/ump-protocol/actions/runs/1",
               "jobs": dict.fromkeys(readiness.JOBS, "success")},
        "checks": {name: {"status": "PASS", "evidence": ["reviewed-fixture"]} for name in readiness.CHECKS},
    }


def evaluate(evidence, *, clean=True, digest=DIGEST, commit=COMMIT):
    return readiness.evaluate(evidence, commit=commit, clean=clean, manifest_digest=digest)["status"]


class ReadinessTests(unittest.TestCase):
    def test_complete_synthetic_evidence_passes(self):
        self.assertEqual(evaluate(complete_evidence()), "READY")

    def test_unresolved_critical_has_priority_over_missing_evidence(self):
        record = complete_evidence()
        record["checks"]["security_critical"] = {"status": "BLOCKED", "evidence": ["fixture-advisory"]}
        self.assertEqual(evaluate(record, digest=None), "BLOCKED")

    def test_owner_approval_requires_review(self):
        record = complete_evidence()
        record["checks"]["owner_approval"]["status"] = "REVIEW"
        self.assertEqual(evaluate(record), "REQUIRES_REVIEW")

    def test_wrong_commit_or_dirty_tree_cannot_pass(self):
        self.assertEqual(evaluate(complete_evidence(), commit="2" * 40), "NOT_READY")
        self.assertEqual(evaluate(complete_evidence(), clean=False), "NOT_READY")

    def test_artifact_manifest_is_bound_to_evidence(self):
        self.assertEqual(evaluate(complete_evidence(), digest="d" * 64), "NOT_READY")

    def test_missing_or_skipped_jobs_cannot_pass(self):
        record = complete_evidence()
        record["ci"]["jobs"]["distributed"] = "skipped"
        self.assertEqual(evaluate(record), "NOT_READY")
        del record["ci"]["jobs"]["distributed"]
        self.assertEqual(evaluate(record), "NOT_READY")

    def test_pass_without_evidence_cannot_pass(self):
        record = complete_evidence()
        record["checks"]["conformance"]["evidence"] = []
        self.assertEqual(evaluate(record), "NOT_READY")

    def test_unknown_and_duplicate_fields_are_rejected(self):
        record = complete_evidence()
        record["checks"]["owner_override"] = {"status": "PASS", "evidence": ["fixture"]}
        with self.assertRaises(ValueError):
            evaluate(record)
        with self.assertRaises(ValueError):
            json.loads('{"commit":"first","commit":"second"}', object_pairs_hook=readiness.unique_object)
