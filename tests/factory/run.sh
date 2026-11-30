#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
tag=$(mktemp)
UMP_PROJECT="ump-factory-$(basename "$tag" | tr -cd 'a-zA-Z0-9' | tr '[:upper:]' '[:lower:]')"
export UMP_PROJECT
compose() {
    if [ -n "${UMP_NETWORK_OVERRIDE:-}" ]; then
        set -- -f "$UMP_NETWORK_OVERRIDE" "$@"
    fi
    docker compose -p "$UMP_PROJECT" -f compose.yaml -f compose.distributed.yaml -f compose.factory.yaml --profile factory "$@"
}
tool() { compose run --no-deps --rm -T tools "$@"; }
demo() { tool python examples/factory_demo.py "$@"; }
operator() { sh examples/factory_operator.sh "$@"; }
query() { compose exec -T postgres psql -XAt -v ON_ERROR_STOP=1 -U postgres -d ump "$@"; }
cleanup() {
    rc=$?
    trap - EXIT
    if [ "$rc" -ne 0 ]; then
        compose logs --no-color --tail 45 >&2 || true
    fi
    for slot in stats-v1 stats-v2 validation; do
        name="$UMP_PROJECT-factory-$slot"
        if docker inspect --type container "$name" >/dev/null 2>&1; then
            docker container rm -f "$name" >/dev/null || rc=1
        fi
    done
    compose --profile factory-jobs --profile tools down -v --remove-orphans || rc=1
    unlink "$tag"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

compose up --build -d --wait --wait-timeout 150
compose build tools builder validator
demo bootstrap
tool python -m unittest discover -s tests/factory -v

workflow=$(demo submit)
overlapping=$(demo submit)
first=$(demo waiting "$workflow")
[ "$(demo waiting "$overlapping")" = "$first" ]
compose restart factory
compose up -d --wait --wait-timeout 60 factory
demo field "$first" candidate digest
operator build "$first"
if operator deploy "$first"; then exit 1; fi
operator validate "$first"
digest=$(demo field "$first" build image_digest)
if operator approve "$first" "sha256:0000000000000000000000000000000000000000000000000000000000000000"; then exit 1; fi
operator approve "$first" "$digest"
tool python -m services.factory.operator claim "$first"
compose restart deployment-controller
compose up -d --wait --wait-timeout 60 deployment-controller
operator deploy "$first"
id=$(docker inspect --type container "$UMP_PROJECT-factory-stats-v1" --format '{{.Id}}')
operator deploy "$first"
[ "$(docker inspect --type container "$UMP_PROJECT-factory-stats-v1" --format '{{.Id}}')" = "$id" ]
demo result "$workflow" 1.0.0
demo result "$overlapping" 1.0.0
reuse=$(demo submit)
demo result "$reuse" 1.0.0
reused=$(query <<'SQL'
SELECT count(*) FROM factory.candidates c JOIN factory.requests r ON c.request_id=r.id WHERE r.version='1.0.0';
SQL
)
[ "$reused" -eq 1 ]

update=$(demo submit 1.1.0)
second=$(demo waiting "$update")
# Deliberately change stored source in the disposable integration DB. Builder must reject it before claiming.
original=$(query -v identity="$second" <<'SQL'
SELECT bundle FROM factory.candidates WHERE request_id=:'identity';
SQL
)
query -v identity="$second" <<'SQL'
UPDATE factory.candidates SET bundle = jsonb_set(bundle, ARRAY['src/handlers.py'], '"# outside trusted recipe"')
WHERE request_id=:'identity';
SQL
if operator build "$second"; then exit 1; fi
query -v identity="$second" -v bundle="$original" <<'SQL'
UPDATE factory.candidates SET bundle=:'bundle'::jsonb WHERE request_id=:'identity';
SQL
# Model a process interruption after the actual durable lease was claimed.
compose run --rm --no-deps -T builder python -m services.factory.builder claim-test "$second"
if operator build "$second"; then exit 1; fi
query -v identity="$second" <<'SQL'
UPDATE factory.builds SET lease_until=now()-interval '1 second' WHERE request_id=:'identity';
SQL
operator build "$second"
operator validate "$second"
next=$(demo field "$second" build image_digest)
[ "$next" != "$digest" ]
if operator approve "$second" "$digest"; then exit 1; fi
operator approve "$second" "$next"
operator deploy "$second"
demo result "$update" 1.1.0
preferred=$(demo submit)
demo result "$preferred" 1.1.0
operator rollback "$second"
operator retire "$second"
after_rollback=$(demo submit)
demo result "$after_rollback" 1.0.0
operator revoke "$first"
if docker inspect --type container "$UMP_PROJECT-factory-stats-v1" >/dev/null 2>&1; then exit 1; fi
query < tests/factory/assertions.sql
