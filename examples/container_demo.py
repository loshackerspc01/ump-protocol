"""Submit a request to the Compose Runtime and print its verified artifact."""

import json
from datetime import datetime, timezone
from hashlib import sha256
from urllib.request import Request, urlopen
from uuid import uuid4

runtime = "http://runtime:8080"
document = {
    "protocol_version": "0.1",
    "schema_version": "1",
    "message_type": "execution.request",
    "message_id": str(uuid4()),
    "correlation_id": str(uuid4()),
    "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    "source_service": "compose-demo",
    "capability": "text.normalize",
    "payload": {"text": " UMP   connects services "},
}

request = Request(runtime + "/executions", json.dumps(document).encode(), {"Content-Type": "application/json"})
with urlopen(request, timeout=10) as response:
    execution = json.load(response)
if execution["status"] != "succeeded":
    raise SystemExit(json.dumps(execution["error"]))

reference = execution["artifact_references"][0]
with urlopen(runtime + "/artifacts/" + reference["artifact_id"], timeout=10) as response:
    artifact = response.read()
if sha256(artifact).hexdigest() != reference["sha256"]:
    raise SystemExit("Artifact checksum mismatch")
print(json.dumps({"execution_id": execution["execution_id"], "result": json.loads(artifact)}, indent=2))
