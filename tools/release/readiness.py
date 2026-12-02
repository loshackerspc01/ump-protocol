"""Evaluate release evidence against the policy in the reviewed checkout."""

import argparse
import hashlib
import json
from pathlib import Path
import re

CHECKS = (
    "integration", "normative_contracts", "conformance", "communications", "persistence",
    "artifact_integrity", "authentication", "authorization", "security_critical",
    "security_high", "secrets", "dependencies", "licenses", "artifact_provenance",
    "installation", "upgrade", "rollback", "disaster_recovery", "documentation",
    "governance", "owner_approval",
)
JOBS = ("containers", "distributed", "factory", "cognitive", "adaptive", "studio",
        "federation (two)", "federation (three)", "infrastructure", "release-tools")
STATES = frozenset(("PASS", "FAIL", "MISSING", "REVIEW", "BLOCKED"))
CI_CONCLUSIONS = frozenset(("success", "failure", "cancelled", "skipped", "neutral",
                            "timed_out", "action_required", "stale", "pending"))
EXIT = {"READY": 0, "NOT_READY": 2, "BLOCKED": 3, "REQUIRES_REVIEW": 4}
MAX_BYTES = 1_048_576
RUN_URL = re.compile(
    r"https://github\.com/loshackerspc01/ump-protocol/actions/runs/[1-9][0-9]*(?:/attempts/[1-9][0-9]*)?"
)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate evidence field")
        result[key] = value
    return result


def exact_fields(value, fields):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise ValueError("Invalid evidence object shape")


def hex_value(value, width):
    return isinstance(value, str) and re.fullmatch(f"[a-f0-9]{{{width}}}", value) is not None


def references(value):
    return (isinstance(value, list) and len(value) <= 16
            and all(isinstance(ref, str) and 0 < len(ref.strip()) <= 512 for ref in value))


def read_bounded(filename):
    with Path(filename).open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Evidence exceeds the size limit")
    return data


def evaluate(evidence, *, commit, clean, manifest_digest):
    exact_fields(evidence, ("version", "commit", "artifact_manifest_sha256", "ci", "checks"))
    if type(evidence["version"]) is not int or evidence["version"] != 1:
        raise ValueError("Unsupported evidence version")
    if not hex_value(commit, 40) or not hex_value(evidence["commit"], 40):
        raise ValueError("Commit must be a full lowercase Git SHA")
    digest = evidence["artifact_manifest_sha256"]
    if digest is not None and not hex_value(digest, 64):
        raise ValueError("Artifact manifest must be identified by SHA-256")

    ci = evidence["ci"]
    exact_fields(ci, ("commit", "run", "jobs"))
    if (not hex_value(ci["commit"], 40) or not isinstance(ci["run"], str)
            or not isinstance(ci["jobs"], dict) or set(ci["jobs"]) - set(JOBS)
            or any(not isinstance(v, str) or v not in CI_CONCLUSIONS for v in ci["jobs"].values())):
        raise ValueError("Invalid CI evidence")

    checks = evidence["checks"]
    if not isinstance(checks, dict) or set(checks) - set(CHECKS):
        raise ValueError("Invalid release checks")
    results = {}
    for check in CHECKS:
        if check not in checks:
            results[check] = "MISSING"
            continue
        entry = checks[check]
        exact_fields(entry, ("status", "evidence"))
        state = entry["status"]
        refs = entry["evidence"]
        if not isinstance(state, str) or state not in STATES or not references(refs):
            raise ValueError("Invalid release check")
        results[check] = state if refs or state != "PASS" else "MISSING"

    results["git_clean"] = "PASS" if clean else "FAIL"
    results["evidence_commit"] = "PASS" if evidence["commit"] == commit else "FAIL"
    results["ci"] = "PASS" if (
        ci["commit"] == commit and RUN_URL.fullmatch(ci["run"])
        and all(ci["jobs"].get(job) == "success" for job in JOBS)
    ) else "MISSING"
    results["artifact_manifest"] = "PASS" if digest and digest == manifest_digest else "MISSING"

    states = set(results.values())
    if "BLOCKED" in states:
        status = "BLOCKED"
    elif states & {"FAIL", "MISSING"}:
        status = "NOT_READY"
    elif "REVIEW" in states:
        status = "REQUIRES_REVIEW"
    else:
        status = "READY"
    return {"status": status, "checked_commit": commit, "evidence_commit": evidence["commit"], "checks": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence")
    parser.add_argument("--commit", required=True)
    parser.add_argument("--clean", action="store_true")
    parser.add_argument("--artifact-manifest")
    args = parser.parse_args()
    try:
        evidence = json.loads(read_bounded(args.evidence), object_pairs_hook=unique_object)
        digest = hashlib.sha256(read_bounded(args.artifact_manifest)).hexdigest() if args.artifact_manifest else None
        result = evaluate(evidence, commit=args.commit, clean=args.clean, manifest_digest=digest)
    except (OSError, ValueError, RecursionError):
        result = {"status": "NOT_READY", "error": "Evidence is missing, malformed or exceeds its limits"}
    print(json.dumps(result, indent=2, sort_keys=True))
    return EXIT[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
