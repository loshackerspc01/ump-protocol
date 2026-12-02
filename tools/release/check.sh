#!/bin/sh
set -eu
case $# in 1|2) ;; *) printf '%s\n' 'Usage: sh tools/release/check.sh EVIDENCE.json [ARTIFACT-MANIFEST]' >&2; exit 64 ;; esac
evidence="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
manifest=''
if [ "$#" -eq 2 ]; then manifest="$(cd "$(dirname "$2")" && pwd)/$(basename "$2")"; fi
cd "$(dirname "$0")/../.."
image=$(awk '/^FROM python:/ {print $2; exit}' infrastructure/docker/python.Dockerfile)
commit=$(git rev-parse HEAD)
changes=$(git status --porcelain)
set -- docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
    --user "$(id -u):$(id -g)" \
    --mount "type=bind,source=$PWD/tools/release,target=/gate,readonly" \
    --mount "type=bind,source=$evidence,target=/evidence.json,readonly"
if [ -n "$manifest" ]; then set -- "$@" --mount "type=bind,source=$manifest,target=/manifest,readonly"; fi
set -- "$@" "$image" python -B /gate/readiness.py /evidence.json --commit "$commit"
if [ -z "$changes" ]; then set -- "$@" --clean; fi
if [ -n "$manifest" ]; then set -- "$@" --artifact-manifest /manifest; fi
exec "$@"
