"""Opt-in, authenticated MCP and A2A subsets for the cognitive gateway."""

import os
from uuid import uuid4

from fastapi import Depends, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder

from . import store

MCP_VERSION = "2025-11-25"
A2A_VERSION = "0.3.0"
PREFIX = "urn:ump:cognitive:"
ID_SCHEMA = {"type": "object", "properties": {"request_id": {"type": "string", "format": "uuid"}},
             "required": ["request_id"], "additionalProperties": False}


def attach(app, *, owner, body, view, cancel):
    if os.environ.get("UMP_COGNITIVE_INTEROP") != "1":
        return

    def inspect(principal, request_id):
        with store.open_db() as db:
            return jsonable_encoder(view(store.owned(db, principal, request_id)))

    def rpc(document, methods):
        request_id = document.get("id")
        method = document.get("method")
        params = document.get("params", {})
        base = {"jsonrpc": "2.0", "id": request_id}
        if (document.get("jsonrpc") != "2.0" or not isinstance(method, str) or not isinstance(params, dict)
                or type(request_id) not in (int, str, type(None))):
            return base | {"error": {"code": -32600, "message": "Invalid Request"}}
        if method not in methods:
            return base | {"error": {"code": -32601, "message": "Method not found"}}
        try:
            result = methods[method](params)
            return Response(status_code=202) if "id" not in document else base | {"result": result}
        except (ValueError, HTTPException, KeyError, TypeError):
            return base | {"error": {"code": -32602, "message": "Invalid or unavailable parameters"}}

    @app.post("/mcp")
    def mcp(request: Request, document=Depends(body), principal=Depends(owner)):
        if request.headers.get("origin"):
            raise HTTPException(403, "Browser origins are disabled")
        if request.headers.get("mcp-protocol-version", MCP_VERSION) != MCP_VERSION:
            raise HTTPException(400, "Unsupported MCP version")
        def call(params):
            name, args = params["name"], params.get("arguments", {})
            actions = {"submit": lambda: view(store.create(principal, args)),
                       "status": lambda: inspect(principal, args["request_id"])}
            value = jsonable_encoder(actions[name]())
            return {"content": [{"type": "text", "text": value["state"]}], "structuredContent": value}

        def read(params):
            import json

            uri = params["uri"]
            if not uri.startswith(PREFIX):
                raise ValueError("Unsupported resource")
            return {"contents": [{"uri": uri, "mimeType": "application/json",
                                  "text": json.dumps(inspect(principal, uri[len(PREFIX):]))}]}

        return rpc(document, {
            "initialize": lambda p: {"protocolVersion": MCP_VERSION, "capabilities": {"tools": {}, "resources": {}},
                                     "serverInfo": {"name": "ump-cognitive", "version": "0.4.0"}},
            "notifications/initialized": lambda p: {},
            "ping": lambda p: {},
            "tools/list": lambda p: {"tools": [
                {"name": "submit", "description": "Submit an owner-scoped document analysis",
                 "inputSchema": {"type": "object", "required": ["request_id", "session_id", "user_input"]}},
                {"name": "status", "description": "Inspect an owned request", "inputSchema": ID_SCHEMA},
            ]},
            "tools/call": call,
            "resources/templates/list": lambda p: {"resourceTemplates": [
                {"uriTemplate": PREFIX + "{requestId}", "name": "Owned cognitive request", "mimeType": "application/json"}]},
            "resources/list": lambda p: {"resources": []},
            "resources/read": read,
        })

    @app.get("/.well-known/agent-card.json")
    def card():
        return {"protocolVersion": A2A_VERSION, "name": "UMP Cognitive", "description": "Owner-scoped document analysis",
                "url": os.environ.get("UMP_AGENT_URL", "http://cognitive:8080/a2a"), "preferredTransport": "JSONRPC",
                "version": "0.4.0", "capabilities": {"streaming": False, "pushNotifications": False},
                "defaultInputModes": ["text/plain", "application/json"], "defaultOutputModes": ["application/json"],
                "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}}, "security": [{"bearer": []}],
                "skills": [{"id": "document-analysis", "name": "Document analysis", "description": "Verified text analysis",
                            "tags": ["documents"]}]}

    def task(result):
        state = {"COMPLETED": "completed", "PARTIALLY_COMPLETED": "completed", "WAITING_CLARIFICATION": "input-required",
                 "WAITING_APPROVAL": "auth-required", "FAILED": "failed", "CANCELLED": "canceled", "EXPIRED": "failed"}
        output = {"kind": "task", "id": result["request_id"], "contextId": result["session_id"],
                  "status": {"state": state.get(result["state"], "working")}}
        if result["response"] and result["response"].get("report"):
            output["artifacts"] = [{"artifactId": result["evaluation"]["evaluation_id"],
                                    "parts": [{"kind": "data", "data": result["response"]}]}]
        return output

    @app.post("/a2a")
    def a2a(document=Depends(body), principal=Depends(owner)):
        def send(params):
            message = params["message"]
            if message["role"] != "user" or message.get("kind", "message") != "message" or message.get("taskId"):
                raise ValueError("Unsupported message")
            parts = message["parts"]
            text = [part["text"] for part in parts if part["kind"] == "text"]
            inputs = [part["data"] for part in parts if part["kind"] == "data"]
            if len(text) != 1 or len(inputs) > 1 or len(parts) != len(text) + len(inputs):
                raise ValueError("Unsupported parts")
            source = inputs[0] if inputs else {}
            if source.keys() - {"document_text", "document_id", "knowledge_query"}:
                raise ValueError("Unsupported data")
            request = source | {"request_id": message["messageId"], "session_id": message.get("contextId", str(uuid4())),
                                "user_input": text[0]}
            if "contextId" not in message:
                from uuid import NAMESPACE_URL, uuid5
                request["session_id"] = str(uuid5(NAMESPACE_URL, message["messageId"]))
            return task(view(store.create(principal, request)))

        return rpc(document, {"message/send": send, "tasks/get": lambda p: task(inspect(principal, p["id"])),
                              "tasks/cancel": lambda p: task(cancel(p["id"], principal))})
