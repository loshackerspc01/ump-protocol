"""Write and verify one Registry/Runtime fixture across container replacement."""

from hashlib import sha256
import json
import sys

from test_services import NORMALIZER, REGISTRY, RUNTIME, http, register, registration_token, request


def write():
    manifest = NORMALIZER | {"service_id": "persistence", "capability": "test.persistence"}
    code, data = register(manifest, token=registration_token())
    assert (code, data) == (200, {"created": True, "manifest": manifest})
    req = request()
    code, body = http(RUNTIME + "/executions", req)
    assert code == 200, (code, body)
    print(json.dumps({"manifest": manifest, "request": req, "response": json.loads(body)}))


def verify():
    fixture = json.load(sys.stdin)
    code, body = http(REGISTRY + "/capabilities/test.persistence")
    assert (code, json.loads(body)) == (200, fixture["manifest"])
    response = fixture["response"]
    assert response["status"] == "succeeded"
    code, body = http(RUNTIME + "/executions/" + response["execution_id"])
    assert (code, json.loads(body)) == (200, response)
    code, body = http(RUNTIME + "/executions", fixture["request"])
    assert (code, json.loads(body)) == (200, response)
    artifact = response["artifact_references"][0]
    code, body = http(RUNTIME + "/artifacts/" + artifact["artifact_id"])
    assert code == 200, (code, body)
    assert sha256(body).hexdigest() == artifact["sha256"]
    assert json.loads(body) == {"text": "UMP test"}
    print("Manifest, execution, replay and artifact survived container replacement")


def registry_offline():
    fixture = json.load(sys.stdin)
    assert http(RUNTIME + "/healthz")[0] == 503
    assert http(RUNTIME + "/executions", request())[0] == 503
    code, body = http(RUNTIME + "/executions", fixture["request"])
    assert (code, json.loads(body)) == (200, fixture["response"])
    print("Runtime refuses new discovery and replays committed results while Registry is offline")


if __name__ == "__main__":
    {"write": write, "verify": verify, "registry-offline": registry_offline}[sys.argv[1]]()
