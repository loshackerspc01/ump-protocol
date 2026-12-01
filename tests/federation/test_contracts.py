"""Transport-independent checks for the opt-in Federation profile."""

from datetime import timedelta
from unittest import TestCase
from uuid import uuid4

from fastapi import HTTPException

from services.contracts import ContractError, check
from services.distributed.wire import now, stamp
from services.federation import model, runner
from ump.federation import PeerTransport


class FederationContracts(TestCase):
    def test_artifact_is_canonical_and_destination_scoped(self):
        workflow = uuid4()
        schema = model.RUNTIME["classifier"]["input_schema"]
        record = model.artifact({"text": "Test de federación"}, "ump-a", "ump-b", workflow, uuid4(), schema)
        self.assertEqual(model.verify_artifact(record, "ump-a", "ump-b", workflow, schema), record["data"])
        self.assertTrue(record["reference"].startswith("ump-artifact://ump-a/"))
        with self.assertRaises(HTTPException):
            model.verify_artifact(record, "ump-a", "ump-c", workflow, schema)
        with self.assertRaises(ContractError):
            model.verify_artifact(record | {"data": {"text": "Unapproved data"}}, "ump-a", "ump-b", workflow, schema)

    def test_incompatible_version_is_rejected(self):
        identity = {
            "instance_id": "ump-b", "instance_name": "UMP B", "public_identity": "a" * 64,
            "trust_domain": "domain-b", "region": "region-b", "environment_id": "tests", "status": "ACTIVE",
            "identity_expiration": stamp(now() + timedelta(seconds=30)), "supported_features": ["execution"],
            "protocol_versions": ["0.7"],
        }
        check("federation-identity", identity)
        with self.assertRaises(ContractError):
            check("federation-identity", identity | {"protocol_versions": ["0.8"]})

    def test_remote_workflow_id_is_stable_per_authenticated_sender(self):
        identity, correlation = str(uuid4()), str(uuid4())
        doc = {"idempotency_key": identity, "correlation_id": correlation, "budget_seconds": 10,
               "artifact": {"data": {"text": "Scoped retry"}}}
        first, workflow = model.remote_workflow("ump-a", doc, "analyzer")
        repeated, duplicate = model.remote_workflow("ump-a", doc, "analyzer")
        other, _ = model.remote_workflow("ump-c", doc, "analyzer")
        self.assertEqual((first, workflow), (repeated, duplicate))
        self.assertNotEqual(first, other)
        self.assertEqual(workflow["tasks"][0]["target_service"], model.RUNTIME["analyzer"]["service_id"])

    def test_transport_rejects_dynamic_paths_with_no_network_call(self):
        peer = PeerTransport("ump-b", "f" * 64, "/cert", "/key", "/ca")
        for path in ("https://other.example/catalog", "/executions/../local", "/hello?origin=ump-a"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                peer.call(path)

    def test_event_bridge_rejects_events_outside_checkpoint(self):
        correlation = uuid4()
        event = {"message_id": str(uuid4()), "instance_id": "ump-b", "peer_id": "ump-a",
                 "correlation_id": str(correlation), "event": "execution.completed", "timestamp": stamp(now())}

        class Destination:
            def call(self, path):
                return {"items": [{"sequence": 8, "event": event}, {"sequence": 7, "event": event}]}

        row = {"id": uuid4(), "event_cursor": 6, "peer_id": "ump-b", "correlation_id": correlation,
               "document": {"origin_instance_id": "ump-a"}}
        with self.assertRaises(ContractError):
            runner.receive_events(None, Destination(), "/executions/job", row)
