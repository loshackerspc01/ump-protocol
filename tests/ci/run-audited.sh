#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."

case "$1" in
    containers) suite=integration ;;
    release-tools) suite=release ;;
    distributed|factory|cognitive|adaptive|studio|infrastructure) suite=$1 ;;
    *) exit 2 ;;
esac
evidence=$2
mkdir -p "$evidence"
umask 077
raw=$(mktemp)
trap 'unlink "$raw"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

status=0
sh "tests/$suite/run.sh" >"$raw" 2>&1 || status=$?
image=$(awk '/^FROM python:/ {print $2; exit}' infrastructure/docker/python.Dockerfile)
report="$evidence/$1.log"
printf 'Suite %s exited with status %s.\n' "$1" "$status" >"$report"

if ! docker run --rm --network none --read-only --user "$(id -u):$(id -g)" \
    -v "$PWD:/audit:ro" -v "$raw:/input.log:ro" "$image" \
    python /audit/tests/ci/diagnostics.py /input.log >>"$report"; then
    printf '%s\n' "Diagnostic projection unavailable. Raw output was withheld." >>"$report"
    if [ "$status" -eq 0 ]; then status=1; fi
fi
cat "$report"
exit "$status"
