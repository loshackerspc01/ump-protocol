from uuid import uuid4


def request():
    return {
        "protocol_version": "0.1",
        "schema_version": "1",
        "message_type": "execution.request",
        "message_id": str(uuid4()),
        "correlation_id": str(uuid4()),
        "source_service": "test",
        "timestamp": "2026-11-30T15:00:00Z",
        "capability": "text.normalize",
        "payload": {"text": " UMP    test "},
    }
