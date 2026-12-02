#!/bin/sh
# Run the same verified diamond workload on a disposable single-replica Compose project.
set -eu
cd "$(dirname "$0")/../.."
scratch=$(mktemp -d)
tag=$(basename "$scratch" | tr -cd '[:alnum:]' | tr '[:upper:]' '[:lower:]')
project="ump8-benchmark-$tag"

compose() {
    if [ -n "${UMP_NETWORK_OVERRIDE:-}" ]; then
        set -- -f "$UMP_NETWORK_OVERRIDE" "$@"
    fi
    docker compose -p "$project" -f compose.yaml -f compose.distributed.yaml "$@"
}

cleanup() {
    rc=$?
    trap - EXIT
    if [ "$rc" -ne 0 ]; then compose ps >&2 || true; fi
    compose --profile tools down -v --remove-orphans >&2 || rc=1
    rmdir "$scratch"
    exit "$rc"
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
compose up --build -d --wait --wait-timeout 150 >&2
compose build tools >&2
compose run --no-deps --rm -T tools python examples/distributed_demo.py register >&2
compose run --no-deps --rm -T tools python tests/infrastructure/workflow.py benchmark
