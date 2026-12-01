"""Best-effort OTLP export of synthetic Runtime observations."""

from datetime import datetime
import logging
import os

from ump.ai import ClientError, outbound
from . import model

LOG = logging.getLogger("ump.adaptive.telemetry")


def nanos(instant):
    if isinstance(instant, str):
        instant = datetime.fromisoformat(instant)
    return str(int(instant.timestamp() * 1_000_000) * 1000)


def span(trace_id, span_id, name, start, end, success, **attributes):
    return {"traceId": trace_id, "spanId": span_id, "name": name, "kind": 1,
            "startTimeUnixNano": nanos(start), "endTimeUnixNano": nanos(end),
            "status": {"code": 1 if success else 2},
            "attributes": [{"key": key.replace("_", "."), "value": {"stringValue": str(value)}}
                           for key, value in attributes.items() if value is not None]}


def payload(observation):
    traceparent = observation["traceparent"]
    trace_id, root_id = traceparent.split("-")[1:3]
    workflow = observation["workflow_id"]
    spans = [span(trace_id, root_id, "ump.workflow", observation["created_at"], observation["finished_at"],
                  observation["status"] == "COMPLETED", ump_workflow_id=workflow,
                  ump_correlation_id=observation["correlation_id"])]
    for task in observation["tasks"]:
        if not (task["execution_id"] and task["started_at"] and task["finished_at"]):
            continue
        item = span(trace_id, model.uid(task["execution_id"], "telemetry").hex[:16], "ump.task",
                    task["started_at"], task["finished_at"], task["status"] == "COMPLETED",
                    ump_task_id=task["task_id"], ump_execution_id=task["execution_id"],
                    ump_capability=task["capability_id"], ump_service=task["service_id"],
                    ump_service_version=task["service_version"])
        spans.append(item | {"parentSpanId": root_id})
    return {"resourceSpans": [{"resource": {"attributes": [
        {"key": "service.name", "value": {"stringValue": "ump-adaptive"}},
        {"key": "deployment.environment.name", "value": {"stringValue": model.ENVIRONMENT}},
    ]}, "scopeSpans": [{"scope": {"name": "ump.runtime.observation", "version": "0.5"}, "spans": spans}]}]}


def export(observation):
    if os.environ.get("UMP_ADAPTIVE_OTEL") != "1" or not observation or not observation["traceparent"]:
        return
    try:
        outbound("otel-collector", "/v1/traces", port=4318, method="POST", body=payload(observation), timeout=1)
    except ClientError:
        LOG.warning("OTLP collector unavailable")
