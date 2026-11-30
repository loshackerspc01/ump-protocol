import unittest
from uuid import uuid4

from jsonschema import Draft202012Validator

from services.builtin import NORMALIZER
from services.contracts import ContractError, SCHEMAS, check
from services.runtime.app import terminal_messages
from unittest.mock import patch


def request():
    return {
        "protocol_version": "0.1",
        "schema_version": "1",
        "message_type": "execution.request",
        "message_id": str(uuid4()),
        "correlation_id": str(uuid4()),
        "source_service": "test",
        "timestamp": "2026-11-30T15:00:00Z",
        "capability": "text.normalize",
        "payload": {"text": " UMP    test "},
    }


class ContractTests(unittest.TestCase):
    def test_all_schemas_are_valid(self):
        for name, schema in SCHEMAS.items():
            with self.subTest(name=name):
                Draft202012Validator.check_schema(schema)

    def test_manifest_version_and_uri(self):
        check("manifest", NORMALIZER)
        for invalid in (
            {"service_version": "1.01.0"}, {"service_version": "1.0.0\n"}, {"service_id": "normalize\n"},
            {"input_schema": "relative.json"}, {"permissions": ["one", "one"]},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ContractError):
                check("manifest", NORMALIZER | invalid)

    def test_request_envelope(self):
        req = request()
        check("execution-request", req)
        for invalid in (
            {"protocol_version": "0.2"}, {"timestamp": "2026-02-31T15:00:00Z"}, {"message_id": "not-uuid"},
            {"target_service": "normalize"}, {"workflow_id": str(uuid4())}, {"unexpected": 1},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ContractError):
                check("execution-request", req | invalid)

    def test_completion_event_carries_correlation_and_reference(self):
        req = request() | {
            "workflow_id": str(uuid4()), "task_id": "normalize",
            "trace_context": {"traceparent": "00-0123456789abcdef0123456789abcdef-0123456789abcdef-01"},
        }
        execution_id = str(uuid4())
        response, event, artifact_id, artifact = terminal_messages(req, NORMALIZER, execution_id)
        self.assertEqual(artifact, b'{"text":"UMP test"}')
        self.assertEqual(response["artifact_references"][0]["artifact_id"], artifact_id)
        self.assertEqual(event["artifact_references"], response["artifact_references"])
        for key in ("correlation_id", "workflow_id", "task_id", "trace_context"):
            self.assertEqual(event[key], req[key])
        self.assertEqual(event["causation_id"], req["message_id"])
        self.assertEqual(event["execution_id"], execution_id)
        with self.assertRaises(ContractError):
            check("event", event | {"message_type": "execution.failed"})
        with self.assertRaises(ContractError):
            check("execution-response", response | {"error": {"code": "bad", "message": "bad", "retryable": False}})

    def test_invalid_output_cannot_yield_a_completion(self):
        with patch("services.runtime.app.normalize", return_value={"text": 5}), self.assertLogs(
            "services.runtime.app", level="ERROR"
        ):
            response, event, artifact_id, artifact = terminal_messages(request(), NORMALIZER, str(uuid4()))
        self.assertEqual(response["status"], "failed")
        self.assertEqual(event["message_type"], "execution.failed")
        self.assertNotIn("artifact_references", response)
        self.assertIsNone(artifact_id)
        self.assertIsNone(artifact)
