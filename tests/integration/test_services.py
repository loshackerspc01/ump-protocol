from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from services.builtin import NORMALIZER
from services.contracts import check
from test_contracts import request

REGISTRY = "http://registry:8080"
RUNTIME = "http://runtime:8080"


def http(url, body=None, *, raw=None, token=None):
    headers = {}
    if body is not None or raw is not None:
        headers["Content-Type"] = "application/json"
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    req = Request(url, data=json.dumps(body).encode() if body is not None else raw, headers=headers)
    try:
        with urlopen(req, timeout=10) as response:
            return response.status, response.read()
    except HTTPError as exc:
        with exc:
            return exc.code, exc.read()


def registration_token():
    return Path("/run/ump/registration/token").read_text().strip()


def register(manifest, *, token=None):
    code, data = http(REGISTRY + "/manifests", manifest, token=token)
    return code, json.loads(data)


class ReferenceServicesTests(unittest.TestCase):
    def test_health_and_seeded_discovery(self):
        for base in (REGISTRY, RUNTIME):
            status, body = http(base + "/healthz")
            self.assertEqual((status, json.loads(body)), (200, {"status": "ok"}))
        status, body = http(REGISTRY + "/capabilities/text.normalize")
        self.assertEqual((status, json.loads(body)), (200, NORMALIZER))

    def test_registration_auth_validation_immutability_and_order(self):
        manifest = NORMALIZER | {"service_id": "counter", "capability": "test.counter", "service_version": "2.0.0"}
        token = registration_token()
        self.assertEqual(register(manifest)[0], 401)
        self.assertEqual(register(manifest, token="wrong")[0], 401)
        self.assertEqual(register(manifest | {"permissions": "all"}, token=token)[0], 422)
        self.assertEqual(register(manifest, token=token), (200, {"created": True, "manifest": manifest}))
        self.assertEqual(register(manifest, token=token), (200, {"created": False, "manifest": manifest}))
        self.assertEqual(register(manifest | {"permissions": ["example"]}, token=token)[0], 409)

        latest = manifest | {"service_version": "10.0.0"}
        self.assertEqual(register(latest, token=token)[0], 200)
        status, body = http(REGISTRY + "/capabilities/test.counter")
        self.assertEqual((status, json.loads(body)), (200, latest))
        status, body = http(REGISTRY + "/capabilities/test.counter?service_id=counter&version=2.0.0")
        self.assertEqual((status, json.loads(body)), (200, manifest))
        self.assertEqual(http(REGISTRY + "/capabilities/test.counter?version=2.0.0")[0], 422)
        self.assertEqual(http(REGISTRY + "/capabilities/test.counter%0A")[0], 422)
        self.assertEqual(http(RUNTIME + "/executions", request() | {"capability": "test.counter"})[0], 422)

    def test_execution_rejects_invalid_input_and_missing_capability(self):
        self.assertEqual(http(RUNTIME + "/executions", request() | {"payload": {"text": 1}})[0], 422)
        self.assertEqual(http(RUNTIME + "/executions", request() | {"capability": "unknown.cap"})[0], 404)
        self.assertEqual(http(RUNTIME + "/executions", raw=b'{"payload":{},"payload":{}}')[0], 400)
        self.assertEqual(http(RUNTIME + "/executions", raw=b'{"x":1e999}')[0], 400)
        self.assertEqual(http(RUNTIME + "/executions", raw=b"x" * 65_537)[0], 413)
        self.assertEqual(http(RUNTIME + "/executions/" + str(uuid4()))[0], 404)
        self.assertEqual(http(RUNTIME + "/artifacts/" + str(uuid4()))[0], 404)

    def test_execution_artifact_and_concurrent_idempotency(self):
        req = request() | {"target_service": "normalize", "service_version": "0.1.0"}
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: http(RUNTIME + "/executions", req), range(6)))
        self.assertTrue(all(status == 200 for status, _ in results), results)
        response = json.loads(results[0][1])
        self.assertTrue(all(json.loads(body) == response for _, body in results))
        check("execution-response", response)
        self.assertEqual(response["status"], "succeeded")
        self.assertEqual(response["causation_id"], req["message_id"])
        self.assertEqual(response["correlation_id"], req["correlation_id"])
        self.assertEqual(http(RUNTIME + "/executions", req | {"payload": {"text": "different"}})[0], 409)

        status, body = http(RUNTIME + "/executions/" + response["execution_id"])
        self.assertEqual((status, json.loads(body)), (200, response))
        reference = response["artifact_references"][0]
        status, body = http(RUNTIME + "/artifacts/" + reference["artifact_id"])
        self.assertEqual(status, 200)
        self.assertEqual(sha256(body).hexdigest(), reference["sha256"])
        self.assertEqual(json.loads(body), {"text": "UMP test"})
