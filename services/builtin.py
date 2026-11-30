"""The fixed service binding shared by the reference Registry and Runtime."""

from .contracts import SCHEMA_BASE

NORMALIZER = {
    "protocol_version": "0.1",
    "service_id": "normalize",
    "service_version": "0.1.0",
    "capability": "text.normalize",
    "input_schema": SCHEMA_BASE + "normalize-input.json",
    "output_schema": SCHEMA_BASE + "normalize-output.json",
    "permissions": [],
}
