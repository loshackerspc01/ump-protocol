"""Export correlation-only spans to an optional collector in the local domain."""

import logging
import os
from uuid import uuid5

from services.observability import span
from services.distributed.wire import now
from ump.ai import ClientError, outbound
from .model import NAMESPACE, VERSION, config

log = logging.getLogger(__name__)


def export(row, state):
    if os.environ.get("UMP_FED_OTEL") != "1":
        return
    document = row["document"] or {}
    trace = document.get("trace_context", {}).get("traceparent")
    if not trace:
        return
    _, trace_id, parent_id, _ = trace.split("-")
    local = config()["identity"]
    item = span(trace_id, uuid5(NAMESPACE, f"{local['instance_id']}:{row['id']}:federation").hex[:16],
                "ump.federation.delegate", row["created_at"], now(), state == "COMPLETED",
                ump_instance_id=local["instance_id"], ump_peer_id=row["peer_id"], ump_workflow_id=row["workflow_id"],
                ump_task_id=row["task_id"], ump_remote_execution_id=row["id"], ump_correlation_id=row["correlation_id"],
                ump_retry_count=row["tries"]) | {"parentSpanId": parent_id}
    resource = {"attributes": [{"key": "service.name", "value": {"stringValue": "ump-federation"}},
                               {"key": "deployment.environment.name", "value": {"stringValue": local["environment_id"]}}]}
    body = {"resourceSpans": [{"resource": resource, "scopeSpans": [
        {"scope": {"name": "ump.federation", "version": VERSION}, "spans": [item]}
    ]}]}
    try:
        outbound("federation-otel", "/v1/traces", port=4318, method="POST", body=body, timeout=1)
    except ClientError:
        log.warning("Local federation OTLP collector unavailable")
