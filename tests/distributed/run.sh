#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
repeats=${UMP_DISTRIBUTED_REPEATS:-3}
case "$repeats" in [1-9]|1[0-5]) ;; *) exit 2 ;; esac

tag=$(mktemp)
project="ump-distributed-$(basename "$tag" | tr -cd 'a-zA-Z0-9' | tr '[:upper:]' '[:lower:]')"
compose() {
    if [ -n "${UMP_NETWORK_OVERRIDE:-}" ]; then
        set -- -f "$UMP_NETWORK_OVERRIDE" "$@"
    fi
    docker compose -p "$project" -f compose.yaml -f compose.distributed.yaml -f tests/distributed/compose.test.yaml "$@"
}
cleanup() {
    rc=$?
    trap - EXIT
    if [ "$rc" -ne 0 ]; then
        compose logs --no-color --tail 70 >&2 || true
    fi
    compose --profile tools --profile extension --profile probes down -v --remove-orphans || rc=1
    unlink "$tag"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

tool() { compose run --no-deps --rm -T tools "$@"; }
scenario() { tool python -m distributed.scenario "$@"; }
query() { compose exec -T postgres psql -XAt -v ON_ERROR_STOP=1 -U postgres -d ump "$@"; }

compose up --build -d --wait --wait-timeout 120
compose build tools storage-probe
compose --profile extension up --build -d --wait --wait-timeout 120 echo

pending=$(scenario create waiting-capability)
scenario state "$pending" WAITING_CAPABILITY
scenario register echo
scenario completed "$pending" waiting-capability
expired=$(scenario capability-timeout)
scenario expired "$expired"
tool python -m unittest discover -s tests/distributed -p 'test_*.py' -v

compose exec -T analyzer python -c '
import sys
exec(sys.stdin.read(), {"__name__": "__main__"})
' direct < tests/distributed/probes.py
compose exec -T echo python -m distributed.probes acl
compose exec -T echo python -m distributed.probes invalid

compose stop outbox-dispatcher
# Keep the workflow budget separate from the lifetime of the single recovered attempt.
outbox=$(scenario create durable-outbox 60 180)
scenario state "$outbox" DISPATCHED
pending_rows=$(query -v workflow="$outbox" <<'SQL'
SELECT count(*) FROM distributed.outbox
WHERE subject='ump.command.echo.0_2_0' AND sent_at IS NULL AND body->>'workflow_id'=:'workflow';
SQL
)
[ "$pending_rows" -eq 1 ]
compose restart --timeout 2 postgres
compose up -d --no-deps --wait --wait-timeout 60 postgres
compose restart runtime orchestrator nats
compose up -d --no-deps --wait --wait-timeout 60 runtime orchestrator
pending_rows=$(query -v workflow="$outbox" <<'SQL'
SELECT count(*) FROM distributed.outbox
WHERE subject='ump.command.echo.0_2_0' AND sent_at IS NULL AND body->>'workflow_id'=:'workflow';
SQL
)
[ "$pending_rows" -eq 1 ]
printf '%s\n' "Pending command survived PostgreSQL and JetStream restart"
compose stop registry
compose up -d --no-deps --wait --wait-timeout 30 outbox-dispatcher
scenario completed "$outbox" durable-outbox
compose start registry
compose up -d --wait --wait-timeout 60 registry

iteration=1
while [ "$iteration" -le "$repeats" ]; do
    restarted=$(scenario create restart-first 14)
    scenario state "$restarted" RUNNING
    compose restart --timeout 2 echo
    scenario completed "$restarted" "restart-first:$restarted" 2
    query -v workflow="$restarted" <<'SQL' | compose exec -T echo python -m distributed.probes late
SELECT body FROM distributed.outbox
WHERE subject='ump.command.echo.0_2_0' AND body->>'workflow_id'=:'workflow' AND body->>'attempt'='1';
SQL
    printf 'Worker restart repetition %s passed\n' "$iteration"
    iteration=$((iteration + 1))
done

compose stop echo
early=$(scenario create out-of-order)
scenario state "$early" DISPATCHED
query -v workflow="$early" <<'SQL' | compose run --no-deps --rm -T echo python -m distributed.probes early
SELECT body FROM distributed.outbox WHERE subject='ump.command.echo.0_2_0' AND body->>'workflow_id'=:'workflow';
SQL
compose restart nats
compose start echo
scenario completed "$early" out-of-order

iteration=1
while [ "$iteration" -le "$repeats" ]; do
    corrupt=$(scenario create await-corruption 50)
    scenario state "$corrupt" RUNNING
    compose stop --timeout 2 orchestrator
    compose exec -T echo python -c '
import sys
from distributed.fault_worker import release_path
release_path(sys.argv[1]).touch(exist_ok=False)
' "$corrupt"
    artifact=$(scenario wait-artifact "$corrupt")
    compose run --no-deps --rm -T storage-probe python -m distributed.probes corrupt "$artifact"
    scenario corrupt-bytes "$artifact"
    compose up -d --no-deps --wait --wait-timeout 60 orchestrator
    scenario corrupt-rejected "$corrupt"
    printf 'Artifact corruption repetition %s passed\n' "$iteration"
    iteration=$((iteration + 1))
done

compose up -d --force-recreate --no-deps --wait --wait-timeout 70 object-storage artifact-store
scenario completed "$outbox" durable-outbox
deleted=$(scenario delete "$outbox")
compose run --no-deps --rm -T storage-probe python -m distributed.probes deleted "$deleted"
query -v workflow="$pending" <<'SQL'
UPDATE artifact.objects SET expires_at=now()
WHERE id=(SELECT execution_id FROM distributed.tasks WHERE workflow_id=:'workflow' AND id='echo');
SQL
expired_artifact=$(query -v workflow="$pending" <<'SQL'
SELECT execution_id FROM distributed.tasks WHERE workflow_id=:'workflow' AND id='echo';
SQL
)
compose run --no-deps --rm -T storage-probe python -m distributed.probes deleted "$expired_artifact"
query < tests/distributed/assertions.sql
