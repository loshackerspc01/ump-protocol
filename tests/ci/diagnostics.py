"""Project safe diagnostic fields from container test output."""

from pathlib import Path
import re
import sys

ROOT = Path("/audit")
CHECKPOINTS = (
    "Admission rejected an unapproved digest and privilege escalation.",
    "NetworkPolicy blocked direct database access",
    "Cognitive Core completed and verified the synthetic request",
    "The three-replica JetStream stream reported a leader before fault injection.",
    "Workflow and artifact survived PostgreSQL and object storage pod restart.",
    "The metrics-backed CPU HPA reached two ready replicas within its configured bound.",
    "Encrypted PostgreSQL and artifact backup restored and verified in a separate namespace.",
    "Helm install, upgrade, rollback and PVC retention verified.",
    "Artifact Store rejected the corrupted bytes",
    "Corruption rejected before the dependent task was admitted",
    "Pending command survived PostgreSQL and JetStream restart",
    "Artifact deletion was confirmed in S3",
    "Per-service broker policy refused foreign results and commands",
    "Runtime completed the original workflow while both Studio services were stopped.",
)
FRAMES = re.compile(r'File "/app/((?:services|tests|examples)/[a-z0-9_/-]+\.py)", line ([0-9]{1,6})')
TEST_TOTAL = re.compile(r"(?:Ran [0-9]{1,4} tests? in [0-9.]+s|[0-9]{1,4} (?:passed|failed) \([0-9.]+s\))")
REPETITION = re.compile(r"(?:Artifact corruption|Worker restart) repetition [0-9]{1,2} passed")
ADAPTIVE_RESULT = re.compile(
    r"Adaptive holdout expected (?:PASS|REJECTED|INCONCLUSIVE), observed (?:PASS|REJECTED|INCONCLUSIVE), "
    r"baseline_ms=(?:[0-9.]{1,12}|None), candidate_ms=(?:[0-9.]{1,12}|None), "
    r"improvement_percent=(?:-?[0-9.]{1,12}|None)"
)
FAILURE = re.compile(r"^(AssertionError|TimeoutError|ConnectionError|RuntimeError|OperationalError|ClientError|Error):")
DOCKER_FAILURE = re.compile(r"(no space left on device|address already in use|unhealthy|failed to solve)", re.I)
INFRA_FAILURE = re.compile(
    r"^Infrastructure failed at (?:node-start|node-registration|image-build|image-import|namespace-setup|"
    r"helm-render|helm-install|admission|workflow|benchmark-single|browser|broker-leadership|workload-recovery|storage-recovery|scale|helm-rollback|autoscaling|backup|restore)\.$"
)
ESCAPE_CODES = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def project(lines):
    omitted = 0
    for original in lines:
        line = ESCAPE_CODES.sub("", original).strip()
        frame = FRAMES.search(line)
        total = TEST_TOTAL.search(line)
        repeat = REPETITION.fullmatch(line)
        checkpoint = next((item for item in CHECKPOINTS if line == item), None)
        failure = FAILURE.match(line)
        docker_failure = DOCKER_FAILURE.search(line)
        if frame and (ROOT / frame[1]).is_file():
            yield f"Traceback {frame[1]}:{frame[2]}"
        elif total:
            yield total[0]
        elif INFRA_FAILURE.fullmatch(line):
            yield line
        elif repeat:
            yield repeat[0]
        elif ADAPTIVE_RESULT.fullmatch(line):
            yield line
        elif checkpoint:
            yield checkpoint
        elif failure:
            yield f"{failure[1]} (details withheld)"
        elif docker_failure:
            yield f"Container diagnostic: {docker_failure[0].lower()}"
        else:
            omitted += 1
    yield f"Omitted {omitted} raw lines from the publishable diagnostic."


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8", errors="replace") as log:
        for record in project(log):
            print(record)
