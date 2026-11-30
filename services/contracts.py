"""Offline validation against the language-independent UMP contracts."""

import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

SCHEMA_ROOT = Path(__file__).resolve().parents[1] / "spec" / "schemas"
SCHEMA_BASE = "https://github.com/loshackerspc01/ump-protocol/spec/0.1/"
SCHEMAS = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in SCHEMA_ROOT.rglob("*.json")}

REGISTRY = Registry().with_resources(
    (schema["$id"], Resource.from_contents(schema)) for schema in SCHEMAS.values()
)
FORMATS = FormatChecker()


class ContractError(ValueError):
    """A document does not satisfy its UMP contract."""


def check(name: str, value: object) -> None:
    schema = SCHEMAS.get(name, {"$ref": SCHEMA_BASE + "common.json#/$defs/" + name})
    validator = Draft202012Validator(schema, registry=REGISTRY, format_checker=FORMATS)
    error = next(validator.iter_errors(value), None)
    if error is not None:
        # Keep untrusted values and arbitrary property names out of public errors.
        raise ContractError(f"Invalid {name} document ({error.validator})")


SCHEMA_IDS = {schema["$id"]: name for name, schema in SCHEMAS.items()}


def check_contract(uri: str, value: object) -> None:
    try:
        name = SCHEMA_IDS[uri]
    except KeyError:
        raise ContractError("Unknown schema URI") from None
    check(name, value)
