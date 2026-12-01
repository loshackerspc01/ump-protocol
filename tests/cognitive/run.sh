#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
mode=${1:-deterministic}
case "$mode" in deterministic|ollama) ;; *) exit 2 ;; esac
tag=$(mktemp)
UMP_PROJECT="ump-cognitive-$(basename "$tag" | tr -cd 'a-zA-Z0-9' | tr '[:upper:]' '[:lower:]')"
UMP_COGNITIVE_INTEROP=1
UMP_COGNITIVE_FACTORY=0
if [ "$mode" = deterministic ]; then UMP_COGNITIVE_FACTORY=1; fi
export UMP_PROJECT UMP_COGNITIVE_FACTORY UMP_COGNITIVE_INTEROP

compose() {
    if [ -n "${UMP_NETWORK_OVERRIDE:-}" ]; then set -- -f "$UMP_NETWORK_OVERRIDE" "$@"; fi
    if [ "$mode" = deterministic ]; then
        set -- -f compose.factory.yaml -f compose.cognitive.yaml --profile factory "$@"
    else
        set -- -f compose.cognitive.yaml -f compose.local-ai.yaml "$@"
    fi
    docker compose -p "$UMP_PROJECT" -f compose.yaml -f compose.distributed.yaml --profile cognitive "$@"
}
tool() { compose run --no-deps --rm -T tools "$@"; }
demo() { tool python examples/cognitive_demo.py "$@"; }
operator() { sh examples/factory_operator.sh "$@"; }
cleanup() {
    rc=$?
    trap - EXIT
    if [ "$rc" -ne 0 ]; then compose logs --no-color --tail 45 >&2 || true; fi
    for slot in stats-v1 validation; do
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
if [ "$mode" = ollama ]; then
    compose build tools
    demo bootstrap
    demo real
    exit 0
fi
compose build tools builder validator
demo bootstrap factory
tool python -m unittest discover -s tests/cognitive -v
document=$(demo ingest)
request_id=$(demo submit "$document")
workflow_id=$(demo baseline "$request_id")
factory_id=$(demo waiting "$request_id")
operator build "$factory_id"
operator validate "$factory_id"
approval=$(demo approval "$request_id" "$workflow_id")
digest=$(printf '%s' "$approval" | tool python -c 'import json,sys; print(json.load(sys.stdin)["image_digest"])')
compose restart cognitive
compose up -d --wait --wait-timeout 60 cognitive
demo approval "$request_id" "$workflow_id"
operator approve "$factory_id" "$digest"
operator deploy "$factory_id"
demo result "$request_id"
demo reuse "$request_id" "$document"
compose stop analyzer
reflection_id=$(demo reflect)
old_workflow=$(demo replanned "$reflection_id")
compose start analyzer
demo recovered "$reflection_id" "$old_workflow"
compose exec -T postgres psql -XAt -v ON_ERROR_STOP=1 -U postgres -d ump < tests/cognitive/assertions.sql
