import unittest
from unittest.mock import patch
from uuid import uuid4

from services.contracts import ContractError
from services.studio.workflows import checked_draft, validate
from services.workers.sample import SERVICES


def definition(tasks):
    return {"workflow_id": str(uuid4()), "correlation_id": str(uuid4()), "timeout_seconds": 30, "tasks": tasks}


def task(name, capability, payload=None, dependencies=None):
    return {"task_id": name, "capability": capability, "timeout_seconds": 5, "max_attempts": 1,
            "payload": payload or {}, "dependencies": dependencies or {}}


class FixtureRegistry:
    def capability(self, name, **kwargs):
        return next((manifest for manifest, _ in SERVICES.values() if manifest["capability"] == name), None)


class StudioValidation(unittest.TestCase):
    def test_modes_and_dependency_contract_validation(self):
        start = task("extract", "sample.extractor", {"text": "fixture"})
        missing = task("stats", "factory.statistics", dependencies={"source": "extract"})
        with patch("services.studio.workflows.client", return_value=FixtureRegistry()):
            self.assertFalse(validate(None, definition([start, missing]), False)["valid"])
            report = validate(None, definition([start, missing]), True)
            self.assertTrue(report["valid"])
            self.assertEqual(report["pending"], ["stats"])
            bad = missing | {"dependencies": {"other": "extract"}}
            self.assertFalse(validate(None, definition([start, bad]), True)["valid"])

    def test_cycle_and_layout_scope(self):
        spec = definition([task("extract", "sample.extractor", {"text": "fixture"}, {"source": "extract"})])
        with self.assertRaisesRegex(ContractError, "cycle"):
            validate(None, spec, False)
        spec = definition([task("extract", "sample.extractor", {"text": "fixture"})])
        with self.assertRaisesRegex(Exception, "Layout must refer"):
            checked_draft({"draft_id": str(uuid4()), "revision": 0, "title": "draft", "definition": spec,
                           "layout": {"other": {"x": 0, "y": 1}}})
