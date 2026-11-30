from datetime import timedelta
import unittest
from uuid import uuid4

from examples.distributed_demo import expect
from examples.factory_demo import factory
from services.common import secret
from services.contracts import ContractError
from services.distributed.auth import call
from services.distributed.wire import now
from services.factory.design import automatic_request, bundle, design, fingerprint, signature
from services.factory.inspection import container_evidence
from services.factory.oci import WORKER_CMD, WORKER_ENV, layer
from services.workers.sample import schema


def request(version="1.1.0"):
    document = automatic_request({"owner": "client", "workflow_id": uuid4(), "correlation_id": uuid4(),
                                  "deadline": now() + timedelta(minutes=5), "task_id": "test"}, uuid4(), version)
    return {key: val for key, val in document.items() if key not in {"workflow_id", "task_id"}}


class TrustedDesignTests(unittest.TestCase):
    def test_bundle_is_reproducible_and_excludes_request_metadata(self):
        document = request()
        spec = design(document)
        files, provenance = bundle(spec)
        self.assertEqual(bundle(spec), (files, provenance))
        self.assertEqual(layer(files), layer(bundle(spec)[0]))
        redacted = files["service-spec.json"]
        self.assertNotIn(document["capability_request_id"], redacted)
        self.assertEqual(provenance["specification_digest"], fingerprint(spec))
        self.assertIn("src/main.py", files)

    def test_contract_permissions_dependencies_and_budgets_are_fail_closed(self):
        for replacement in (
            {"output_schema": schema("analysis")}, {"allowed_dependencies": ["unapproved==1.0"]},
            {"required_permissions": ["engine:admin"]}, {"generation_budget": {"generations": 2,
             "builds": 5, "repairs": 0, "tokens": 1, "cost_micros": 0}},
        ):
            with self.subTest(replacement=replacement), self.assertRaises(ContractError):
                design(request() | replacement)


    def test_inspector_rejects_expanded_container_scope(self):
        config = "sha256:" + "1" * 64
        image = "sha256:" + "2" * 64
        metadata = {
            "Image": image, "Id": "3" * 64, "State": {"Running": True},
            "Config": {"User": "999:999", "Cmd": WORKER_CMD, "Env": WORKER_ENV + ["UMP_VALIDATE_ONLY=1"],
                       "Labels": {"org.ump.project": "test"}},
            "HostConfig": {"Privileged": False, "ReadonlyRootfs": True, "CapAdd": None, "CapDrop": ["ALL"],
                           "SecurityOpt": ["no-new-privileges:true"], "Memory": 192 * 1024 * 1024,
                           "NanoCpus": 500_000_000, "PidsLimit": 32,
                           "Tmpfs": {"/tmp": "rw,noexec,nosuid,size=8m"}},
            "NetworkSettings": {"Networks": {"test_factory-test": {}}}, "Mounts": [],
        }
        self.assertEqual(container_evidence(metadata, config, image, validation=True), "3" * 64)
        for override in (
            {"HostConfig": metadata["HostConfig"] | {"Privileged": True}},
            {"NetworkSettings": {"Networks": {"test_factory-test": {}, "unapproved": {}}}},
            {"Mounts": [{"Type": "bind", "Destination": "/run/ump/identity"}]},
            {"Config": metadata["Config"] | {"Env": metadata["Config"]["Env"] + ["ADDITIONAL_TOKEN=fixture"]}},
        ):
            with self.subTest(fields=list(override)), self.assertRaises(ValueError):
                container_evidence(metadata | override, config, image, validation=True)


class FactoryAPITests(unittest.TestCase):
    def test_resolver_exact_equivalent_and_composition(self):
        exact = {"capability_id": "sample.extractor", "input_schema": schema("text"),
                 "output_schema": schema("text"), "dependencies": {}}
        equivalent = exact | {"capability_id": "factory.normalize", "input_schema": schema("empty"),
                              "dependencies": {"source": schema("text")}}
        composition = exact | {"capability_id": "factory.text-analysis", "output_schema": schema("analysis")}
        for expected, document in (("exact", exact), ("equivalent", equivalent), ("composition", composition),
                                   ("missing", signature()), ("missing", composition | {"service_version": "1.0.0"})):
            with self.subTest(expected=expected):
                response = expect(*factory("/resolve", method="POST", body=document), 200)
                self.assertEqual(response["outcome"], expected)
                if expected == "composition":
                    self.assertEqual([m["service_id"] for m in response["manifests"]], ["extractor", "analyzer"])

    def test_cancel_explicit_request_and_reject_overbroad_requests(self):
        document = request()
        for invalid in ({"required_permissions": ["engine:admin"]}, {"allowed_dependencies": ["unapproved==1.0"]}):
            self.assertEqual(factory("/requests", method="POST", body=document | invalid)[0], 422)
        result = expect(*factory("/requests", method="POST", body=document), 200)
        request_id = result["request_id"]
        self.assertEqual(request_id, document["capability_request_id"])
        self.assertEqual(expect(*factory(f"/requests/{request_id}/cancel", method="POST"), 200)["state"], "CANCELLED")

    def test_reject_worker_self_registration_and_legacy_bypass(self):
        generated = design(request())["manifest"]
        path = "/distributed/manifests"
        self.assertEqual(call("registry", path, body=generated, method="POST")[0], 401)
        self.assertEqual(call("registry", path, body=generated, method="POST", token=secret("registration/token"))[0], 403)
