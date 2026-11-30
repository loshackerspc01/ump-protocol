"""Deterministic designer and repository-owned generation recipe."""

from datetime import datetime, timedelta
from pathlib import Path

from services.common import json_bytes
from services.contracts import ContractError, SCHEMAS, check
from services.distributed.wire import digest, now, stamp, validate_text
from services.workers.sample import schema

CAPABILITY = "factory.statistics"
VERSIONS = {"1.0.0": "stats-v1", "1.1.0": "stats-v2"}
MANAGED = frozenset(VERSIONS.values())
POLICY = "trusted-template/1"
STATISTICS = SCHEMAS["factory-statistics"]["$id"]
REPORT = SCHEMAS["factory-report"]["$id"]
TEMPLATE = Path(__file__).resolve().parents[2] / "templates" / "factory"
RESOURCES = {"cpu_millis": 500, "memory_mib": 192, "storage_mib": 8, "timeout_seconds": 10}


def fingerprint(value) -> str:
    return "sha256:" + digest(json_bytes(value))


def signature() -> dict:
    return {"capability_id": CAPABILITY, "input_schema": schema("empty"), "output_schema": STATISTICS,
            "dependencies": {"source": schema("text")}}


def automatic_request(row, request_id, version):
    return {
        **signature(), "capability_request_id": str(request_id), "service_version": version,
        "description": "Compute words, characters, and mean word length from normalized text",
        "functional_requirements": ["Read the authorized source artifact", "Return deterministic statistics"],
        "acceptance_criteria": ["Validate input and output contracts", "Preserve artifact provenance"],
        "required_permissions": [], "allowed_dependencies": [], "resource_limits": RESOURCES,
        "security_constraints": {"network": "ump-only", "idempotency": "pure"},
        "requested_by": row["owner"], "workflow_id": str(row["workflow_id"]), "task_id": row["task_id"],
        "correlation_id": str(row["correlation_id"]), "priority": 0, "expiration": stamp(row["deadline"]),
        "generation_budget": {"generations": 1, "builds": 2, "repairs": 0, "tokens": 0, "cost_micros": 0},
    }


def design(document: dict) -> dict:
    check("factory-request", document)
    version = document["service_version"]
    if any(document[key] != value for key, value in signature().items()) or version not in VERSIONS:
        raise ContractError("No trusted template satisfies this capability contract")
    if document["required_permissions"] or document["allowed_dependencies"] or document["resource_limits"] != RESOURCES:
        raise ContractError("Trusted template requires its fixed resource profile and no additional permissions or packages")
    validate_text(document)
    manifest = {
        "protocol_version": "0.2", "service_id": VERSIONS[version], "service_version": version,
        "capability": CAPABILITY, "input_schema": document["input_schema"], "output_schema": document["output_schema"],
        "dependencies": document["dependencies"], "idempotency": "pure",
    }
    result = {"request": document, "manifest": manifest, "template": "statistics-v1", "risk": "LOW",
              "health_path": "/healthz", "base_sdk": "ump-reference-distributed-sdk", "policy_version": POLICY,
              "artifact_access": "attempt-grants", "error_policy": "structured-permanent-or-retryable"}
    check("factory-design", result)
    return result


def deadline(document: dict):
    value = datetime.fromisoformat(document["expiration"])
    if not now() < value <= now() + timedelta(minutes=15):
        raise ContractError("Request expiry must be within the next 15 minutes")
    return value


class TrustedTemplateProvider:
    def generate(self, specification: dict) -> dict[str, str]:
        if design(specification["request"]) != specification:
            raise ContractError("Specification is outside the trusted template policy")
        fields = {
            "manifest.json": json_bytes(specification["manifest"]).decode(),
            "service-spec.json": json_bytes({key: value for key, value in specification.items() if key != "request"}
                                             | {"resource_limits": specification["request"]["resource_limits"]}).decode(),
            "schemas/input.schema.json": json_bytes(SCHEMAS["sample-empty"]).decode(),
            "schemas/output.schema.json": json_bytes(SCHEMAS["factory-statistics"]).decode(),
            "schemas/source.schema.json": json_bytes(SCHEMAS["sample-text"]).decode(),
            "src/main.py": (TEMPLATE / "main.py").read_text(),
            "src/handlers.py": (TEMPLATE / "handlers.py").read_text(),
            "Dockerfile": "ARG SDK_BASE\nFROM ${SDK_BASE}\nCOPY . /app/factory-worker/\nUSER 999:999\n"
                          'CMD ["python", "/app/factory-worker/src/main.py"]\n',
            ".dockerignore": "**/__pycache__\n.git\n",
            "README.md": "# Statistics worker\n\nRun with the UMP SDK base and the approved service identity.\n",
            "dependencies.lock": "# The locked UMP SDK supplies all dependencies.\n",
            "tests/test_service.py": "from src.handlers import statistics\n\n"
                                     'assert statistics({}, {"source": {"text": "abc def"}}, 1)["words"] == 2\n',
            "tests/test_contracts.py": "import json\nfrom pathlib import Path\n\n"
                                       'assert json.loads(Path("manifest.json").read_text())["idempotency"] == "pure"\n',
        }
        return fields


def bundle(specification: dict) -> tuple[dict, dict]:
    files = TrustedTemplateProvider().generate(specification)
    provenance = {"provider": "trusted-template", "provider_version": "1", "model": None,
                  "specification_digest": fingerprint(specification),
                  "files": {name: "sha256:" + digest(data.encode()) for name, data in files.items()}}
    return files, provenance
