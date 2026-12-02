#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."

fixture=$(mktemp)
project="ump-test-$(basename "$fixture" | tr -cd 'a-zA-Z0-9' | tr '[:upper:]' '[:lower:]')"
compose() {
    if [ -n "${UMP_NETWORK_OVERRIDE:-}" ]; then
        set -- -f "$UMP_NETWORK_OVERRIDE" "$@"
    fi
    docker compose -p "$project" -f compose.yaml "$@"
}

cleanup() {
    status=$?
    trap - EXIT
    if [ "$status" -ne 0 ]; then
        compose logs --no-color >&2 || true
    fi
    rm -f "$fixture"
    compose --profile tools down -v --remove-orphans || status=1
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

compose config -q
compose up --build -d --wait --wait-timeout 90
compose build tools
compose run --rm -T tools
compose run --rm -T tools python examples/demo.py
compose run --rm -T tools python -m unittest discover -s tests/integration -v
compose run --rm -T tools python tests/integration/persistence.py write > "$fixture"

compose stop registry
compose run --rm -T tools python tests/integration/persistence.py registry-offline < "$fixture"
compose stop runtime registry postgres
compose rm -f runtime registry postgres
compose up -d --wait --wait-timeout 90
compose run --rm -T tools python tests/integration/persistence.py verify < "$fixture"
compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U postgres -d ump < tests/integration/database.sql
