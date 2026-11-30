from dataclasses import dataclass
from collections.abc import Callable, Mapping
from typing import Any
from uuid import uuid4
import json


class UMPError(Exception):
    pass


@dataclass(frozen=True)
class Manifest:
    service_id: str
    version: str
    capability: str
    inputs: Mapping[str, type]
    outputs: Mapping[str, type]
    permissions: tuple[str, ...] = ()


@dataclass(frozen=True)
class Ref:
    task: str
    field: str


@dataclass(frozen=True)
class Task:
    id: str
    capability: str
    inputs: Mapping[str, Any]


Handler = Callable[[dict], dict]
Provisioner = Callable[[str], tuple[Manifest, Handler] | None]


def validate(data, schema):
    if not isinstance(data, dict) or set(data) != set(schema):
        raise UMPError("Fields do not match schema")
    for key, kind in schema.items():
        if type(data[key]) is not kind:
            raise UMPError(f"Invalid type for {key}")
    try:
        return json.loads(json.dumps(data, allow_nan=False))
    except (TypeError, ValueError) as exc:
        raise UMPError("Result is not JSON serializable") from exc


class Runtime:
    def __init__(self, provision: Provisioner | None = None):
        self._services: dict[str, tuple[Manifest, Handler]] = {}
        self._identities: set[tuple[str, str]] = set()
        self.provision = provision  # Trusted local fixture only.
        self.artifacts: dict[str, dict] = {}
        self.events: list[dict] = []

    def register(self, manifest: Manifest, handler: Handler):
        if not all(isinstance(v, str) and v.strip() for v in
                   (manifest.service_id, manifest.version, manifest.capability)):
            raise UMPError("Manifest identity is required")
        identity = (manifest.service_id, manifest.version)
        if manifest.capability in self._services or identity in self._identities:
            raise UMPError("Duplicate capability or service identity")
        if not callable(handler):
            raise UMPError("Handler must be callable")
        for schema in (manifest.inputs, manifest.outputs):
            if not all(isinstance(k, str) and v in (str, int, float, bool, list, dict, type(None))
                       for k, v in schema.items()):
                raise UMPError("Unsupported schema type")
        from types import MappingProxyType
        pinned = Manifest(manifest.service_id, manifest.version, manifest.capability,
                          MappingProxyType(dict(manifest.inputs)),
                          MappingProxyType(dict(manifest.outputs)), tuple(manifest.permissions))
        self._services[pinned.capability] = (pinned, handler)
        self._identities.add(identity)

    def resolve(self, capability):
        if capability not in self._services and self.provision:
            candidate = self.provision(capability)
            if candidate:
                if candidate[0].capability != capability:
                    raise UMPError("Provisioned wrong capability")
                self.register(*candidate)
        if capability not in self._services:
            raise UMPError(f"Capability unavailable: {capability}")
        return self._services[capability]

    def run(self, tasks: list[Task]):
        pending = {t.id: t for t in tasks}
        if len(pending) != len(tasks) or not tasks or any(not t.id for t in tasks):
            raise UMPError("Workflow requires unique nonempty task IDs")
        # Preflight DAG before calling any service.
        deps = {t.id: {v.task for v in t.inputs.values() if isinstance(v, Ref)} for t in tasks}
        if any(not d <= pending.keys() for d in deps.values()):
            raise UMPError("Unknown dependency")
        order = []
        while len(order) < len(tasks):
            ready = [k for k in pending if k not in order and deps[k] <= set(order)]
            if not ready:
                raise UMPError("Workflow contains a cycle")
            order.extend(ready)
        bindings = {k: self.resolve(pending[k].capability) for k in order}
        for k in order:
            manifest, _ = bindings[k]
            t = pending[k]
            if set(t.inputs) != set(manifest.inputs):
                raise UMPError("Task inputs do not match manifest")
            for name, value in t.inputs.items():
                expected = manifest.inputs[name]
                if isinstance(value, Ref):
                    if bindings[value.task][0].outputs.get(value.field) is not expected:
                        raise UMPError("Incompatible output reference")
                elif type(value) is not expected:
                    raise UMPError("Incompatible literal input")
        workflow_id = str(uuid4())
        completed = {}
        for k in order:
            t = pending[k]
            manifest, handler = bindings[k]
            data = {name: self.artifacts[completed[v.task]][v.field] if isinstance(v, Ref) else v
                    for name, v in t.inputs.items()}
            result = validate(handler(validate(data, manifest.inputs)), manifest.outputs)
            artifact_id = str(uuid4())
            self.artifacts[artifact_id] = result
            self.events.append(dict(protocol_version="0.1", event_id=str(uuid4()),
                                    event_type="task.completed", workflow_id=workflow_id,
                                    task_id=k, service_id=manifest.service_id,
                                    service_version=manifest.version, artifact_id=artifact_id))
            completed[k] = artifact_id
        return completed
