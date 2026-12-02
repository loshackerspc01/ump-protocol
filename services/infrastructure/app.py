"""Read approved workload status from a namespace-scoped Kubernetes identity."""

import http.client
import json
import os
from pathlib import Path
import ssl
from urllib.parse import urlencode

from fastapi import Depends, Header, HTTPException, Query

from services.common import api, secret
from services.distributed.auth import authenticate
from services.distributed.wire import now, stamp

IDENTITY = Path("/var/run/secrets/kubernetes.io/serviceaccount")
HOST = "kubernetes.default.svc"
MAX_RESPONSE = 1_048_576

app = api("UMP infrastructure inventory")


def reader(authorization: str = Header(default="")):
    return authenticate(authorization, {"studio-infrastructure": secret("infrastructure/token")})


def query_deployments(limit):
    namespace = os.environ["UMP_KUBE_NAMESPACE"]
    instance = os.environ["UMP_KUBE_INSTANCE"]
    labels = f"app.kubernetes.io/part-of=ump,app.kubernetes.io/instance={instance}"
    params = urlencode({"labelSelector": labels, "limit": limit})
    context = ssl.create_default_context(cafile=str(IDENTITY / "ca.crt"))
    token = (IDENTITY / "token").read_text(encoding="ascii").strip()
    connection = http.client.HTTPSConnection(HOST, timeout=3, context=context)
    try:
        connection.request("GET", f"/apis/apps/v1/namespaces/{namespace}/deployments?{params}",
                           headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise HTTPException(503, "Kubernetes inventory unavailable")
        raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise HTTPException(503, "Kubernetes inventory exceeds its response limit")
        return json.loads(raw)
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise HTTPException(503, "Kubernetes inventory unavailable") from exc
    finally:
        connection.close()


def summarize(item):
    metadata, spec, status = item["metadata"], item["spec"], item.get("status", {})
    desired = spec.get("replicas", 1)
    ready = status.get("readyReplicas", 0)
    observed = status.get("observedGeneration", 0) >= metadata["generation"]
    return {
        "name": metadata["name"], "desired": desired, "ready": ready,
        "available": status.get("availableReplicas", 0),
        "state": "Pending observation" if not observed else "Ready" if ready == desired else "Degraded",
        "images": [container["image"] for container in spec["template"]["spec"]["containers"]],
    }


@app.get("/healthz")
async def health():
    # Network availability is observed on each query. A cluster control-plane outage is transient.
    return {"status": "ok"}


@app.get("/v1/infrastructure/deployments")
def deployments(limit: int = Query(40, ge=1, le=100), _identity=Depends(reader)):
    result = query_deployments(limit)
    return {
        "items": [summarize(item) for item in result["items"]],
        "namespace": os.environ["UMP_KUBE_NAMESPACE"],
        "observed_at": stamp(now()),
        "partial": bool(result.get("metadata", {}).get("continue")),
    }
