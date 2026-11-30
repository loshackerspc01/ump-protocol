"""Independent validation of OCI contents and externally observed container behavior."""

import json
import subprocess
import sys
from tempfile import TemporaryFile
from time import monotonic, sleep

from psycopg.types.json import Jsonb

from services.common import connect
from services.contracts import check_contract
from services.distributed.auth import call
from services.distributed.wire import now, stamp
from . import oci
from .design import POLICY, STATISTICS, fingerprint
from .inspection import container_evidence
from .store import event, get_build, get_request, lock, verified_candidate

ROLE = "ump_validator"


def wait_health():
    limit = monotonic() + 25
    while monotonic() < limit:
        try:
            if call("factory-validation-target", "/healthz")[0] == 200:
                return
        except OSError:
            pass
        sleep(0.2)
    raise ValueError("Candidate health endpoint did not become ready")


def behavior():
    wait_health()
    for text, expected in (("red blue red", (3, 12, 333)), ("UMP", (1, 3, 300)), ("é é", (2, 3, 100))):
        code, payload = call("factory-validation-target", "/execute", method="POST", body={"text": text})
        if code != 200:
            raise ValueError("Valid input failed external validation")
        response = json.loads(payload)
        check_contract(STATISTICS, response)
        if tuple(response[key] for key in ("words", "characters", "mean_word_length_hundredths")) != expected:
            raise ValueError("Independent statistical oracle disagreed")
    for value in ({"text": " "}, {"text": 5}, {"text": "x" * 4097}, {"unexpected": "bad"}):
        if call("factory-validation-target", "/execute", method="POST", body=value)[0] != 422:
            raise ValueError("Candidate accepted an invalid or oversized input")
    return ["external-health", "independent-oracle", "contract-rejection", "input-size", "isolated-container"]


def scan(build, candidate):
    manifest, _ = oci.image(oci.CANDIDATES, build["image_digest"])
    config = json.loads(oci.blob(oci.CANDIDATES, manifest["config"]))
    expected, diff_id = oci.layer(candidate["bundle"])
    actual = oci.blob(oci.CANDIDATES, manifest["layers"][-1])
    if (expected != actual or config["rootfs"]["diff_ids"][-1] != diff_id
        or manifest["config"]["digest"] != build["config_digest"]
        or manifest["annotations"] != {"org.opencontainers.image.base.digest": build["base_digest"],
                                       "org.ump.candidate.digest": candidate["digest"]}
        or config["config"]["User"] != "999:999" or config["config"]["Cmd"] != oci.WORKER_CMD):
        raise ValueError("OCI contents violate the approved static recipe")
    source = f"registry:oci-registry:5000/{oci.CANDIDATES}@{build['image_digest']}"
    # Stream to a scratch file so output is bounded independently of request memory.
    with TemporaryFile(dir="/tmp") as output:
        subprocess.run(["/syft", "scan", source, "-o", "cyclonedx-json"], stdout=output, check=True, timeout=70)
        if not 0 < output.tell() <= 6 * 1024 * 1024:
            raise ValueError("SBOM exceeds configured budget")
        output.seek(0)
        sbom = json.load(output)
    tools = sbom.get("metadata", {}).get("tools", {})
    components = sbom.get("components", [])
    if not components:
        raise ValueError("Scanner returned no component inventory")
    return {"status": "passed", "severity": "info", "image_digest": build["image_digest"],
            "time": stamp(now()), "tool": "Syft 1.44.0", "tools": tools, "packages": len(components),
            "annotated_licenses": sum(bool(item.get("licenses")) for item in components),
            "added_packages": 0, "native_vulnerability_db": "not-evaluated",
            "evidence": ["content-addressed OCI manifest", "exact trusted source layer", "fixed non-root image configuration"],
            "sbom": sbom}


def validate(request_id, inspect):
    with connect(ROLE) as db:
        lock(db, request_id)
        record = get_request(db, request_id, active=True)
        candidate = verified_candidate(db, request_id)
        built = get_build(db, request_id)
        prior = db.execute("SELECT report FROM factory.validations WHERE request_id=%s", (request_id,)).fetchone()
        if prior:
            return prior["report"]
        event(db, record["document"], "validation.started", "validating", source="validator", image_digest=built["image_digest"])
    assessment = {}
    passed = False
    try:
        container_evidence(inspect, built["config_digest"], built["image_digest"], validation=True)
        assessment["checks"] = behavior()
        assessment["security"] = scan(built, candidate)
        passed = True
    except (ValueError, KeyError, OSError, subprocess.SubprocessError):
        assessment["failure"] = "Container conformance or image inventory rejected"
    report = {"policy_version": POLICY, "image_digest": built["image_digest"], "passed": passed, **assessment}
    with connect(ROLE) as db:
        lock(db, request_id)
        get_request(db, request_id, active=True)
        saved = db.execute("""
            INSERT INTO factory.validations (request_id,image_digest,report,digest,passed)
            VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING report
        """, (request_id, built["image_digest"], Jsonb(report), fingerprint(report), passed)).fetchone()
        if saved:
            event(db, record["document"], "security.scan_completed" if passed else "security.scan_failed",
                  "validated" if passed else "quarantined", source="validator", image_digest=built["image_digest"])
            event(db, record["document"], "validation.completed" if passed else "validation.failed",
                  "validated" if passed else "quarantined", source="validator", image_digest=built["image_digest"])
            if passed:
                event(db, record["document"], "approval.requested", "awaiting-approval", source="validator",
                      image_digest=built["image_digest"])
        else:
            report = db.execute("SELECT report FROM factory.validations WHERE request_id=%s", (request_id,)).fetchone()["report"]
    return report


def preflight(request_id, base_digest):
    """Reconstruct the exact image without executing or importing candidate bytes."""
    with connect(ROLE) as db:
        get_request(db, request_id, active=True)
        candidate = verified_candidate(db, request_id)
        built = get_build(db, request_id)
    if built["base_digest"] != base_digest:
        raise ValueError("The operator SDK digest does not match the build")
    with TemporaryFile(dir="/tmp") as base:
        while block := sys.stdin.buffer.read(1024 * 1024):
            if base.tell() + len(block) > oci.MAX_ARCHIVE:
                raise ValueError("SDK base archive exceeds validation budget")
            base.write(block)
        base.seek(0)
        image_digest, config_digest = oci.assemble(base, base_digest, request_id, candidate, persist=False)
    if (image_digest, config_digest) != (built["image_digest"], built["config_digest"]):
        raise ValueError("Built image differs from the trusted SDK and file-only recipe")
    oci.image(oci.CANDIDATES, image_digest)
    return config_digest, image_digest


if __name__ == "__main__":
    if sys.argv[1] == "preflight":
        print(*preflight(*sys.argv[2:]))
    else:
        request_id = sys.argv[1]
        evidence = json.load(sys.stdin)
        report = validate(request_id, evidence[0])
        public = report | {"security": {key: value for key, value in report.get("security", {}).items() if key != "sbom"}}
        print(json.dumps(public))
        sys.exit(0 if report["passed"] else 1)
