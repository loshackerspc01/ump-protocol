#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
tag=$(mktemp)
project="ump-adaptive-$(basename "$tag" | tr -cd 'a-zA-Z0-9' | tr '[:upper:]' '[:lower:]')"
export UMP_ADAPTIVE_FIXTURE_CACHE=1

compose() {
    if [ "${UMP_ADAPTIVE_MEASURED:-0}" != 1 ]; then
        set -- -f tests/adaptive/compose.timing.yaml "$@"
    fi
    if [ -n "${UMP_NETWORK_OVERRIDE:-}" ]; then set -- -f "$UMP_NETWORK_OVERRIDE" "$@"; fi
    if [ "${UMP_ADAPTIVE_OTEL_TEST:-0}" = 1 ]; then
        set -- -f compose.observability.yaml --profile observability "$@"
    fi
    docker compose -p "$project" -f compose.yaml -f compose.distributed.yaml -f compose.factory.yaml \
        -f compose.cognitive.yaml -f compose.adaptive.yaml --profile factory --profile cognitive --profile adaptive "$@"
}
tool() { compose run --no-deps --rm -T tools "$@"; }
demo() { tool python examples/adaptive_demo.py "$@"; }
cleanup() {
    rc=$?
    trap - EXIT
    if [ "$rc" -ne 0 ]; then compose logs --no-color --tail 55 >&2 || true; fi
    compose --profile tools down -v --remove-orphans || rc=1
    unlink "$tag"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

compose up --build -d --wait --wait-timeout 150
compose build tools
tool python -m unittest discover -s tests/adaptive -v
demo bootstrap
compose stop adaptive adaptive-validator adaptive-policy
native_ids=$(demo native)
compose exec -T postgres psql -XAt -v ON_ERROR_STOP=1 -v ids="$native_ids" -U postgres -d ump <<'SQL'
SELECT json_build_object('native_baseline_ms',
    json_agg(round(extract(epoch FROM (finished_at-created_at))*1000) ORDER BY created_at),
    'completed',count(*))
FROM distributed.workflows WHERE id=ANY(string_to_array(:'ids',',')::uuid[]) AND status='COMPLETED';
SQL
compose up -d --wait --wait-timeout 65 adaptive adaptive-validator adaptive-policy
demo cognition
proposal=$(demo baseline)
demo check-prerequisites "$proposal"
demo cancel "$proposal"
experiment=$(demo experiment "$proposal")
compose restart adaptive adaptive-validator
compose up -d --wait --wait-timeout 60 adaptive adaptive-validator
demo promote "$proposal" "$experiment"
demo exercise
compose stop analyzer
demo regression
degraded=$(demo experiment "$proposal")
demo reject "$proposal" "$degraded"
demo rollback "$proposal" "$experiment"
compose start analyzer
compose exec -T postgres psql -XAt -v ON_ERROR_STOP=1 -U postgres -d ump < tests/adaptive/assertions.sql

if [ "${UMP_ADAPTIVE_OTEL_TEST:-0}" = 1 ]; then
    compose logs --no-color otel-collector | awk '/Name *: ump.workflow/{workflow=1} /Name *: ump.task/{task=1} END {exit !(workflow && task)}'
fi
