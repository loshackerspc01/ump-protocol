"""Optional browser-facing read projections and scoped UMP delegation."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import os
import re
from time import monotonic
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, StreamingResponse

from services.common import api, read_document, secret
from services.contracts import SCHEMAS
from services.distributed.wire import now
from ump.ai import ClientError, outbound
from ump.federation import FederationClient

from . import session as auth, workflows

app = api("UMP Studio")
ROOT = "/api/v1/studio"
FACTORY = os.environ.get("UMP_STUDIO_FACTORY") == "1"
COGNITIVE = os.environ.get("UMP_STUDIO_COGNITIVE") == "1"
ADAPTIVE = os.environ.get("UMP_STUDIO_ADAPTIVE") == "1"
FEDERATION = os.environ.get("UMP_STUDIO_FEDERATION") == "1"
INFRASTRUCTURE = os.environ.get("UMP_STUDIO_INFRASTRUCTURE") == "1"
LIMIT = Query(25, ge=1, le=60)
OFFSET = Query(0, ge=0, le=1000)
CURSOR = Query(0, ge=0, lt=2**63)

@app.middleware("http")
async def cache_policy(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(ClientError)
async def unavailable(request, exc):
    status = exc.status if exc.status in {400, 401, 403, 404, 409, 422, 429} else 503
    return JSONResponse({"detail": "The authorized UMP service rejected the request." if status < 500
                         else "An upstream UMP service is unavailable."}, status_code=status)


def upstream(host, path, token=None, *, method="GET", body=None, maximum=262144):
    data, _ = outbound(host, path, token=token, method=method, body=body, maximum=maximum)
    return json.loads(data) if data else None


def capability(flag):
    if not flag:
        raise HTTPException(503, "This UMP component is not configured")


def page(rows, offset, limit):
    return {"items": rows, "next_offset": offset + limit if len(rows) == limit else None}


@app.get("/healthz")
def health():
    with auth.db() as connection:
        connection.execute("SELECT count(*) FROM studio.services")
    return {"status": "ok"}


@app.post(ROOT + "/session")
def signin(request: Request, response: Response, body=Depends(read_document)):
    return auth.login(request, response, body)


@app.get(ROOT + "/session")
def identity(actor=Depends(auth.current)):
    return {"actor": actor.actor, "owner": actor.owner, "role": actor.role, "csrf": actor.csrf,
            "features": {"factory": FACTORY, "cognitive": COGNITIVE, "adaptive": ADAPTIVE, "federation": FEDERATION,
                         "infrastructure": INFRASTRUCTURE and actor.role == "approver"}}


@app.get(ROOT + "/infrastructure/deployments")
def infrastructure(actor=Depends(auth.current)):
    capability(INFRASTRUCTURE)
    if actor.role != "approver":
        raise HTTPException(403, "Infrastructure reader access required")
    return upstream("infrastructure-api", "/v1/infrastructure/deployments", secret("infrastructure/token"))


@app.delete(ROOT + "/session", status_code=204)
def signout(response: Response, actor=Depends(auth.mutation)):
    auth.logout(response, actor)


@app.get(ROOT + "/openapi.json")
def openapi(actor=Depends(auth.current)):
    return app.openapi()


def read_events(connection, owner, *, after=0, workflow=None, request=None, limit=50, newest=False):
    constraints = ["owner=%s"]
    data = [owner]
    if after:
        constraints.append("sequence>%s")
        data.append(after)
    if workflow:
        constraints.append("workflow_id=%s")
        data.append(workflow)
    if request:
        constraints.append("request_id=%s")
        data.append(str(request))
    direction = "DESC" if newest else "ASC"
    where = " AND ".join(constraints)
    return connection.execute(f"""
        SELECT sequence,message_id,type,source,task_id,workflow_id,request_id,correlation_id,at
        FROM studio.events WHERE {where} ORDER BY sequence {direction} LIMIT %s
    """, (*data, limit)).fetchall()


@app.get(ROOT + "/overview")
def overview(actor=Depends(auth.current)):
    with auth.db() as connection:
        counts = connection.execute("""
            SELECT (SELECT count(*) FROM studio.services) AS services,
                (SELECT count(*) FROM studio.workflows WHERE owner=%s AND status='RUNNING') AS workflows,
                (SELECT count(*) FROM studio.factory_requests WHERE owner=%s AND state IN ('REQUESTED','PROVISIONING')) AS factory,
                (SELECT count(*) FROM studio.artifacts WHERE owner=%s) AS artifacts
        """, (actor.owner, actor.owner, actor.owner)).fetchone()
        events = read_events(connection, actor.owner, newest=True, limit=15)
    return {"counts": counts | {"factory": counts["factory"] if FACTORY else None}, "events": events}


def check_health(host):
    try:
        outbound(host, "/healthz", timeout=1.5, maximum=4096)
    except ClientError:
        return "Unavailable"
    return "Healthy"


@app.get(ROOT + "/topology")
def topology(actor=Depends(auth.current)):
    components = [
        ("runtime", "UMP Runtime", "orchestration"), ("registry", "Registry", "discovery"),
        ("artifact-store", "Artifact Store", "artifact storage"),
    ]
    edges = [("runtime", "registry"), ("runtime", "artifact-store")]
    for enabled, host, name, role, link in (
        (COGNITIVE, "cognitive", "Cognitive Core", "AI consumer", ("cognitive", "runtime")),
        (FACTORY, "factory", "Factory", "provisioning", ("runtime", "factory")),
        (ADAPTIVE, "adaptive", "Adaptive Runtime", "operational learning", ("adaptive", "runtime")),
    ):
        if enabled:
            components.append((host, name, role))
            edges.append(link)
    with ThreadPoolExecutor(max_workers=6) as check:
        states = list(check.map(check_health, (entry[0] for entry in components)))
    return {"nodes": [{"id": host, "title": name, "caption": role, "status": status, "instance_id": "local"}
                      for (host, name, role), status in zip(components, states)],
            "edges": [{"source": source, "target": target} for source, target in edges], "source": "declared-config"}


@app.get(ROOT + "/services")
def services(limit: int = LIMIT, offset: int = OFFSET, actor=Depends(auth.current)):
    with auth.db() as connection:
        rows = connection.execute("""
            SELECT * FROM studio.services ORDER BY service_id,version LIMIT %s OFFSET %s
        """, (limit, offset)).fetchall()
    return page(rows, offset, limit)


@app.get(ROOT + "/contracts/{name}")
def contract(name: str, actor=Depends(auth.current)):
    schema = SCHEMAS.get(name)
    if not schema or not name.startswith(("sample-", "factory-", "cognitive-", "workflow-definition")):
        raise HTTPException(404, "Unknown Studio contract")
    return schema


@app.get(ROOT + "/workflows")
def workflow_list(limit: int = LIMIT, offset: int = OFFSET, actor=Depends(auth.current)):
    with auth.db() as connection:
        rows = connection.execute("""
            SELECT id,status,correlation_id,created_at,finished_at FROM studio.workflows
            WHERE owner=%s ORDER BY created_at DESC,id LIMIT %s OFFSET %s
        """, (actor.owner, limit, offset)).fetchall()
    return page(rows, offset, limit)


@app.get(ROOT + "/workflows/{workflow_id}")
def workflow(workflow_id: UUID, actor=Depends(auth.current)):
    record = workflows.client(actor).status(str(workflow_id))
    with auth.db() as connection:
        tasks = connection.execute("""
            SELECT task_id,specification FROM studio.workflow_tasks WHERE owner=%s AND workflow_id=%s ORDER BY task_id
        """, (actor.owner, workflow_id)).fetchall()
        revision = connection.execute("""
            SELECT r.layout FROM studio.submissions s JOIN studio.drafts d ON d.id=s.draft_id
            JOIN studio.revisions r ON r.draft_id=s.draft_id AND r.revision=s.revision
            WHERE s.id=%s AND d.owner=%s
        """, (workflow_id, actor.owner)).fetchone()
    return record | {"definition_tasks": [item["specification"] for item in tasks],
                     "layout": revision["layout"] if revision else {}}


@app.post(ROOT + "/workflows/{workflow_id}/cancel")
def cancel(workflow_id: UUID, actor=Depends(auth.developer)):
    value = workflows.client(actor).cancel(str(workflow_id))
    with auth.db() as connection:
        workflows.audit(connection, actor, "workflow.cancelled", workflow_id)
    return value


@app.post(ROOT + "/validate")
def validate(body=Depends(read_document), actor=Depends(auth.developer)):
    return workflows.validate(actor, body, FACTORY)


@app.post(ROOT + "/drafts", status_code=201)
def save_draft(body=Depends(read_document), actor=Depends(auth.developer)):
    return workflows.save(actor, body)


@app.get(ROOT + "/drafts")
def drafts(actor=Depends(auth.current)):
    with auth.db() as connection:
        rows = connection.execute("""
            SELECT id,title,current_revision,updated_at FROM studio.drafts WHERE owner=%s ORDER BY updated_at DESC LIMIT 40
        """, (actor.owner,)).fetchall()
    return {"items": rows}


@app.get(ROOT + "/drafts/{draft_id}")
def draft(draft_id: UUID, revision: int | None = None, actor=Depends(auth.current)):
    with auth.db() as connection:
        return workflows.get(connection, actor, draft_id, revision)


@app.get(ROOT + "/drafts/{draft_id}/revisions")
def revisions(draft_id: UUID, actor=Depends(auth.current)):
    with auth.db() as connection:
        workflows.get(connection, actor, draft_id)
        rows = connection.execute("SELECT revision,title,created_at FROM studio.revisions WHERE draft_id=%s ORDER BY revision DESC",
                                  (draft_id,)).fetchall()
    return {"items": rows}


@app.post(ROOT + "/drafts/{draft_id}/execute", status_code=202)
def submit(draft_id: UUID, body=Depends(read_document), actor=Depends(auth.developer)):
    return workflows.execute(actor, draft_id, body, FACTORY)


@app.get(ROOT + "/artifacts")
def artifacts(limit: int = LIMIT, offset: int = OFFSET, actor=Depends(auth.current)):
    with auth.db() as connection:
        rows = connection.execute("""
            SELECT reference FROM studio.artifacts WHERE owner=%s
            ORDER BY reference->>'created_at' DESC,id LIMIT %s OFFSET %s
        """, (actor.owner, limit, offset)).fetchall()
    return page([item["reference"] for item in rows], offset, limit)


@app.get(ROOT + "/artifacts/{artifact_id}")
def artifact(artifact_id: UUID, actor=Depends(auth.current)):
    with auth.db() as connection:
        row = connection.execute("SELECT reference FROM studio.artifacts WHERE owner=%s AND id=%s",
                                 (actor.owner, artifact_id)).fetchone()
    if not row:
        raise HTTPException(404, "Artifact unavailable")
    return {"reference": row["reference"], "data": workflows.client(actor).artifact(row["reference"])}


@app.get(ROOT + "/factory/requests")
def factory_requests(limit: int = LIMIT, offset: int = OFFSET, actor=Depends(auth.current)):
    capability(FACTORY)
    with auth.db() as connection:
        rows = connection.execute("""
            SELECT id,capability,version,state,workflow_id,deadline,created_at FROM studio.factory_requests
            WHERE owner=%s ORDER BY created_at DESC,id LIMIT %s OFFSET %s
        """, (actor.owner, limit, offset)).fetchall()
    return page(rows, offset, limit)


def get_factory(actor, request_id):
    capability(FACTORY)
    with auth.db() as connection:
        row = connection.execute("""
            SELECT id,capability,version,workflow_id,deadline FROM studio.factory_requests WHERE owner=%s AND id=%s
        """, (actor.owner, request_id)).fetchone()
    if not row:
        raise HTTPException(404, "Factory request unavailable")
    status = upstream("factory", f"/requests/{request_id}", auth.upstream_tokens(actor.owner)["runtime"])
    return row | status


@app.get(ROOT + "/factory/requests/{request_id}")
def factory_request(request_id: UUID, actor=Depends(auth.current)):
    return get_factory(actor, request_id)


@app.get(ROOT + "/factory/requests/{request_id}/sbom")
def sbom(request_id: UUID, actor=Depends(auth.current)):
    capability(FACTORY)
    connection = http.client.HTTPConnection("factory", 8080, timeout=10)
    try:
        connection.request("GET", f"/requests/{request_id}/sbom", headers={
            "Authorization": "Bearer " + auth.upstream_tokens(actor.owner)["runtime"], "Accept": "application/json",
        })
        response = connection.getresponse()
        if response.status != 200:
            raise ClientError(response.status)
        length = response.getheader("Content-Length", "")
        if (not length.isdigit() or not 0 < int(length) <= 32 * 1024 * 1024
                or response.getheader("Content-Type", "").split(";")[0] != "application/json"):
            raise HTTPException(502, "Factory inventory exceeds the supported download envelope")
    except (OSError, http.client.HTTPException) as exc:
        connection.close()
        raise ClientError(503) from exc
    except (ClientError, HTTPException):
        connection.close()
        raise

    def chunks():
        try:
            left = int(length)
            while left:
                part = response.read(min(left, 65536))
                if not part:
                    break
                left -= len(part)
                yield part
        finally:
            connection.close()

    return StreamingResponse(chunks(), media_type="application/json", headers={
        "Content-Length": length,
        "Content-Disposition": f'attachment; filename="ump-sbom-{request_id}.json"',
    })


@app.post(ROOT + "/factory/requests/{request_id}/decision")
def approval(request_id: UUID, body=Depends(read_document), actor=Depends(auth.approver),
             x_ump_approval_token: str = Header(default="")):
    if (body.keys() != {"image_digest", "grant"} or type(body["grant"]) is not bool
        or not isinstance(body["image_digest"], str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", body["image_digest"])):
        raise HTTPException(422, "Provide an exact OCI digest and a decision")
    value = get_factory(actor, request_id)
    if value["deadline"] <= now() or (value.get("validation") or {}).get("image_digest") != body["image_digest"]:
        raise HTTPException(409, "The selected evaluation is stale")
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,96}", x_ump_approval_token):
        raise HTTPException(401, "Independent Factory operator credential required")
    result = upstream("factory-policy", f"/approvals/{request_id}", x_ump_approval_token, method="POST", body=body)
    with auth.db() as connection:
        workflows.audit(connection, actor, "factory.approval_granted" if body["grant"] else "factory.approval_denied", request_id)
    return result


@app.get(ROOT + "/events")
async def events(request: Request, after: int = CURSOR, workflow_id: UUID | None = None,
                 request_id: UUID | None = None, stream: bool = False, actor=Depends(auth.current)):
    cursor = after
    resumed = request.headers.get("last-event-id", "")
    if resumed:
        if not re.fullmatch(r"[0-9]{1,19}", resumed) or int(resumed) >= 2**63:
            raise HTTPException(422, "Invalid event sequence")
        cursor = max(cursor, int(resumed))

    def read(position, newest=False):
        with auth.db() as connection:
            return read_events(connection, actor.owner, after=position, workflow=workflow_id,
                               request=request_id, limit=50, newest=newest)

    if not stream:
        rows = await asyncio.to_thread(read, cursor, cursor == 0)
        return {"items": rows, "next_after": max((row["sequence"] for row in rows), default=cursor)}

    async def frames():
        position = cursor
        deadline = monotonic() + 18
        yield ": studio\n\n"
        while monotonic() < deadline and not await request.is_disconnected():
            try:
                await asyncio.to_thread(auth.current, request)
            except HTTPException:
                break
            for row in await asyncio.to_thread(read, position):
                position = row["sequence"]
                data = json.dumps(jsonable_encoder(row), separators=(",", ":"))
                yield f"id: {position}\ndata: {data}\n\n"
            await asyncio.sleep(0.7)

    return StreamingResponse(frames(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.get(ROOT + "/audit")
def audit(after: int = CURSOR, limit: int = LIMIT, actor=Depends(auth.current)):
    with auth.db() as connection:
        rows = connection.execute("""
            SELECT sequence,actor,operation,resource,result,created_at FROM studio.audit
            WHERE owner=%s AND sequence>%s ORDER BY sequence LIMIT %s
        """, (actor.owner, after, limit)).fetchall()
    return {"items": rows, "next_after": rows[-1]["sequence"] if rows else after}


@app.get(ROOT + "/metrics")
def metrics(actor=Depends(auth.current)):
    value = upstream("runtime", "/distributed/metrics", auth.upstream_tokens(actor.owner)["runtime"])
    return {key: value[key] for key in ("active_workflows", "mean_workflow_seconds", "tasks")}


@app.get(ROOT + "/cognitive/memory")
def memory(actor=Depends(auth.current)):
    capability(COGNITIVE)
    return upstream("cognitive", "/v1/memory", auth.upstream_tokens(actor.owner)["cognitive"])


@app.post(ROOT + "/cognitive/knowledge/search")
def search(body=Depends(read_document), actor=Depends(auth.mutation)):
    capability(COGNITIVE)
    return upstream("cognitive", "/v1/knowledge/search", auth.upstream_tokens(actor.owner)["cognitive"], method="POST", body=body)


@app.post(ROOT + "/cognitive/requests", status_code=202)
def cognitive(body=Depends(read_document), actor=Depends(auth.developer)):
    capability(COGNITIVE)
    return upstream("cognitive", "/v1/cognitive/requests", auth.upstream_tokens(actor.owner)["cognitive"], method="POST", body=body)


@app.get(ROOT + "/cognitive/requests/{request_id}")
def cognitive_status(request_id: UUID, actor=Depends(auth.current)):
    capability(COGNITIVE)
    return upstream("cognitive", f"/v1/cognitive/requests/{request_id}", auth.upstream_tokens(actor.owner)["cognitive"])


@app.get(ROOT + "/adaptive/{resource}")
def adaptive(resource: str, limit: int = LIMIT, offset: int = OFFSET, actor=Depends(auth.current)):
    capability(ADAPTIVE)
    paths = {"recommendations": f"recommendations?limit={limit}&offset={offset}", "procedures": "procedures",
             "performance": "performance", "experiences": f"experiences?limit={limit}&offset={offset}",
             "promotions": f"promotions?limit={limit}"}
    if resource not in paths:
        raise HTTPException(404, "Adaptive resource unavailable")
    return upstream("adaptive", "/v1/adaptive/" + paths[resource], auth.upstream_tokens(actor.owner)["adaptive"])


def federation_client():
    capability(FEDERATION)
    return FederationClient(secret("federation-read/token"))


@app.get(ROOT + "/federation")
def federation_snapshot(actor=Depends(auth.current)):
    return federation_client().snapshot()


@app.get(ROOT + "/federation/executions/{workflow_id}")
def federation_executions(workflow_id: UUID, actor=Depends(auth.current)):
    return federation_client().executions(workflow_id, actor.owner)


@app.get(ROOT + "/federation/events")
async def federation_events(request: Request, after: int = CURSOR, stream: bool = False,
                            actor=Depends(auth.current)):
    client = federation_client()
    resumed = request.headers.get("last-event-id", "")
    if resumed:
        if not re.fullmatch(r"[0-9]{1,19}", resumed) or int(resumed) >= 2**63:
            raise HTTPException(422, "Invalid event sequence")
        after = max(after, int(resumed))

    def read(position):
        records = client.call(f"/events?after={position}")["items"]
        return [row | {"type": row["kind"], "source": row["peer_id"]} for row in records]

    if not stream:
        rows = await asyncio.to_thread(read, after)
        return {"items": list(reversed(rows)), "next_after": max((row["sequence"] for row in rows), default=after)}

    async def frames():
        position = after
        deadline = monotonic() + 18
        yield ": federation\n\n"
        while monotonic() < deadline and not await request.is_disconnected():
            try:
                await asyncio.to_thread(auth.current, request)
                rows = await asyncio.to_thread(read, position)
            except (HTTPException, ClientError):
                break
            for row in rows:
                position = row["sequence"]
                yield f"id: {position}\ndata: {json.dumps(row, separators=(',', ':'))}\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(frames(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
