"""Exercise reference trust boundaries against actual mTLS endpoints."""

from datetime import timedelta
import http.client
import ssl
import sys
from time import monotonic, sleep
from urllib.parse import quote
from uuid import uuid4

from services.distributed.wire import now, stamp
from services.federation import model
from ump.ai import ClientError


def reject(operation, status):
    try:
        operation()
    except ClientError as exc:
        assert exc.status == status, exc
    else:
        raise AssertionError(f"Expected denial {status}")


def hello_document(peer):
    identity = model.own()
    return {"protocol_version": model.VERSION, "origin_instance_id": identity["instance_id"],
            "target_instance_id": peer, "message_id": str(uuid4()),
            "expiration": stamp(now() + timedelta(seconds=22)), "identity": identity}


def gateway_probe():
    peer_id = "ump-b"
    with model.db() as db:
        peer = model.peer(db, peer_id)
    gateway = model.transport(peer)
    bad_pin = model.transport(peer | {"fingerprint": "0" * 64})
    reject(lambda: bad_pin.call("/catalog"), 403)

    context = ssl.create_default_context(cafile=model.ROOT / "ca.pem")
    connection = http.client.HTTPSConnection(peer["host"], 8443, context=context, timeout=3)
    try:
        connection.request("GET", "/federation/v1/catalog",
                           headers={"X-UMP-Peer-Verify": "SUCCESS",
                                    "X-UMP-Peer-Cert": quote((model.ROOT / "cert.pem").read_text())})
        assert connection.getresponse().status in {400, 403}
    finally:
        connection.close()

    hello = hello_document(peer_id)
    start = monotonic()
    answer = gateway.call("/hello", method="POST", body=hello)
    elapsed = round((monotonic() - start)*1000, 2)
    assert answer["challenge"] == hello["message_id"]
    reject(lambda: gateway.call("/hello", method="POST", body=hello), 409)
    expired = hello | {"message_id": str(uuid4()), "expiration": stamp(now() - timedelta(seconds=2))}
    reject(lambda: gateway.call("/hello", method="POST", body=expired), 403)
    start = monotonic()
    catalog = gateway.call("/catalog")
    discovery = round((monotonic() - start)*1000, 2)
    assert len(catalog["entries"]) >= 1

    identity, workflow, correlation = [str(uuid4()) for _ in range(3)]
    ref = model.artifact({"text": "Explicitly approved synthetic federation test"}, "ump-a", peer_id, workflow,
                         uuid4(), model.RUNTIME["classifier"]["input_schema"])
    payload = {"protocol_version": model.VERSION, "origin_instance_id": "ump-a", "target_instance_id": peer_id,
               "message_id": identity, "idempotency_key": identity, "workflow_id": workflow, "correlation_id": correlation,
               "task_id": "classify", "capability_reference": model.global_id(peer_id, "classifier"),
               "service_version": model.RUNTIME["classifier"]["service_version"], "classification": model.CLASSIFICATION,
               "operation": "execute", "delegation_depth": 1, "budget_seconds": 12,
               "expiration": stamp(now() + timedelta(seconds=24)), "artifact": ref}
    post = lambda body: gateway.call("/executions", method="POST", body=body)
    reject(lambda: post(payload | {"classification": "private"}), 403)
    reject(lambda: post(payload | {"delegation_depth": 2}), 403)
    reject(lambda: post(payload | {"origin_instance_id": "ump-c"}), 403)
    reject(lambda: post(payload | {"artifact": ref | {"checksum_sha256": "0" * 64}}), 422)
    first, duplicate = post(payload), post(payload)
    assert first["remote_workflow_id"] == duplicate["remote_workflow_id"]
    reject(lambda: post(payload | {"correlation_id": str(uuid4())}), 409)
    path = "/executions/" + identity
    deadline = monotonic() + 14
    while monotonic() < deadline and gateway.call(path)["status"] != "COMPLETED":
        sleep(0.4)
    result = gateway.call(path + "/result")
    value = model.verify_artifact(result, peer_id, "ump-a", workflow, model.RUNTIME["classifier"]["output_schema"])
    assert value == {"category": "short"}
    cancelled_id = str(uuid4())
    post(payload | {"message_id": cancelled_id, "idempotency_key": cancelled_id})
    cancelled = f"/executions/{cancelled_id}"
    assert gateway.call(cancelled + "/cancel", method="POST")["status"] == "CANCELLED"
    assert gateway.call(cancelled)["status"] == "CANCELLED"
    reject(lambda: gateway.call(cancelled + "/result"), 409)
    print({"authenticated_negotiation_ms": elapsed, "authenticated_catalog_ms": discovery,
           "remote_deduplicated_workflow": first["remote_workflow_id"], "adversarial_boundary_checks": 9,
           "cancellation_verified": True})


def direct_denied(host, fingerprint, peer_id):
    gateway = model.transport({"host": host, "fingerprint": fingerprint})
    reject(lambda: gateway.call("/hello", method="POST", body=hello_document(peer_id)), 403)
    reject(lambda: gateway.call(f"/executions/{uuid4()}/result"), 403)
    print({"valid_ca_but_explicitly_denied": peer_id, "result_access": 403})


if sys.argv[1] == "gateway":
    gateway_probe()
else:
    direct_denied(*sys.argv[2:])
