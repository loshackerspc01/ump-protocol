import unittest

from services.adaptive import model, validation


class AdaptivePolicy(unittest.TestCase):
    def test_only_exact_independent_transform_is_eligible(self):
        baseline, candidate = model.blueprint(1), model.blueprint(2)
        self.assertTrue(model.equivalent(baseline, candidate))
        for change in ("permissions", "task", "dependency", "version"):
            with self.subTest(change=change):
                proposed = model.blueprint(2)
                if change == "permissions":
                    proposed["permissions"] = ["network"]
                if change == "task":
                    proposed["tasks"].pop()
                if change == "dependency":
                    proposed["tasks"][-1]["requires"]["analysis"] = "report"
                if change == "version":
                    proposed["tasks"][3]["service"] = "unverified"
                self.assertFalse(model.equivalent(baseline, proposed))

    def test_rank_never_admits_unapproved_capabilities(self):
        profiles = {"fast-untrusted": {"samples": 30, "success_rate": 1, "median_ms": 1},
                    "baseline": {"samples": 3, "success_rate": 1, "median_ms": 2000},
                    "candidate": {"samples": 3, "success_rate": 1, "median_ms": 1000}}
        self.assertEqual(model.choose({"baseline", "candidate"}, profiles), "candidate")
        self.assertEqual(model.choose({"baseline"}, profiles), "baseline")
        self.assertIsNone(model.choose(set(), profiles))
        self.assertEqual(model.choose({"baseline", "candidate"}, profiles, min_samples=10), "baseline")

    def test_openly_unknown_metrics_and_cohort_confidence(self):
        rows = [{"status": "COMPLETED", "execution_ms": 120, "queue_ms": None}]
        partial = model.profile(rows)
        self.assertEqual(partial["confidence"], "insufficient")
        self.assertIsNone(partial["cost"]["actual"])
        self.assertIsNone(partial["resources"]["memory"])
        self.assertIsNone(partial["p95_ms"])
        self.assertNotIn("p99_ms", partial)
        self.assertEqual(model.profile(rows * 100)["p99_ms"], 120)

    def test_retries_failures_and_oracle(self):
        metrics = model.profile([{"status": "FAILED"}, {"status": "COMPLETED", "execution_ms": 15, "attempt": 2}])
        self.assertEqual(metrics["retries"], 1)
        self.assertEqual(metrics["success_rate"], 0.5)
        self.assertEqual(model.failure_class("task-timeout"), "SERVICE_TIMEOUT")
        self.assertEqual(model.failure_class("unrecognized"), "UNKNOWN_ERROR")
        self.assertEqual(model.oracle("holdout-a"), {"words": 3, "characters": 13, "category": "short"})

    def test_holdout_is_separate_and_measured_costs_unknown(self):
        self.assertFalse({key for key in model.SOURCES if key.startswith("observation-")} & set(model.HOLDOUT))
        data = validation.summarize([{"duration_ms": 10, "status": "COMPLETED", "tasks": []}])
        self.assertEqual(data["median_ms"], 10)
        self.assertEqual(data["successful"], 1)
        self.assertIsNone(data["cost"]["estimated"])
