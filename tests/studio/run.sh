#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
tag=$(mktemp)
UMP_PROJECT="ump-studio-$(basename "$tag" | tr -cd 'a-zA-Z0-9' | tr '[:upper:]' '[:lower:]')"
UMP_STUDIO_FACTORY=1
UMP_STUDIO_COGNITIVE=1
UMP_STUDIO_ADAPTIVE=1
export UMP_PROJECT UMP_STUDIO_FACTORY UMP_STUDIO_COGNITIVE UMP_STUDIO_ADAPTIVE

proof=${UMP_STUDIO_REPORT_DIR:-$(mktemp -d)}
mkdir -p "$proof"
compose() {
    if [ -n "${UMP_NETWORK_OVERRIDE:-}" ]; then set -- -f "$UMP_NETWORK_OVERRIDE" "$@"; fi
    docker compose -p "$UMP_PROJECT" -f compose.yaml -f compose.distributed.yaml -f compose.factory.yaml \
        -f compose.cognitive.yaml -f compose.adaptive.yaml -f compose.studio.yaml -f tests/studio/compose.tests.yaml \
        --profile factory --profile cognitive --profile adaptive --profile studio "$@"
}
tool() { compose run --no-deps --rm -T tools "$@"; }
operator() { sh examples/factory_operator.sh "$@"; }
browser() {
    stage=$1
    shift
    name="$UMP_PROJECT-browser-$stage"
    rc=0
    compose run --no-deps -T --name "$name" "$@" studio-tests npx playwright test --grep "@$stage" || rc=$?
    docker cp "$name:/proof/." "$proof"
    docker container rm -f "$name" >/dev/null
    return "$rc"
}
cleanup() {
    rc=$?
    trap - EXIT
    if [ "$rc" -ne 0 ]; then compose logs --no-color --tail 38 >&2 || true; fi
    for slot in stats-v1 validation; do
        name="$UMP_PROJECT-factory-$slot"
        if docker inspect --type container "$name" >/dev/null 2>&1; then
            docker container rm -f "$name" >/dev/null || rc=1
        fi
    done
    compose --profile factory-jobs --profile studio-tests --profile tools down -v --remove-orphans || rc=1
    unlink "$tag"
    printf '%s\n' "Studio proof directory: $proof"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if [ "${UMP_STUDIO_COLD_BUILD:-0}" = 1 ]; then
    compose build --no-cache
    compose build --no-cache tools builder validator studio-tests
    compose up --no-build -d --wait --wait-timeout 150
else
    compose up --build -d --wait --wait-timeout 150
    compose build tools builder validator studio-tests
fi
tool python examples/cognitive_demo.py bootstrap factory
tool python -m unittest discover -s tests/studio -v
browser demo
browser operate
browser factory-start
factory_id=$(cat "$proof/factory-id")
workflow_id=$(cat "$proof/workflow-id")
operator build "$factory_id"
operator validate "$factory_id"
browser factory-approve -e UMP_TEST_FACTORY_ID="$factory_id"

# Studio is outside the execution path. Deployment lets Runtime finish while Studio is offline.
compose stop studio-web studio-api
operator deploy "$factory_id"
attempt=0
while [ "$attempt" -lt 45 ]; do
    runtime_status=$(compose exec -T postgres psql -XAt -v ON_ERROR_STOP=1 -v id="$workflow_id" -U postgres -d ump <<'SQL'
SELECT status FROM distributed.workflows WHERE id=:'id';
SQL
)
    case "$runtime_status" in COMPLETED) break ;; FAILED|CANCELLED) exit 1 ;; esac
    attempt=$((attempt + 1))
    sleep 1
done
[ "$runtime_status" = COMPLETED ]
printf '%s\n' "Runtime completed the original workflow while both Studio services were stopped."
compose up -d --wait --wait-timeout 60 studio-web studio-api
browser factory-resume -e UMP_TEST_WORKFLOW_ID="$workflow_id"
compose exec -T postgres psql -XAt -v ON_ERROR_STOP=1 -U postgres -d ump < tests/studio/assertions.sql
