"""Common OTLP JSON span encoding for the reference profiles."""

from datetime import datetime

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
