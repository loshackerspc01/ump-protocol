#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
image=$(awk '/^FROM python:/ {print $2; exit}' infrastructure/docker/python.Dockerfile)
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
    --user "$(id -u):$(id -g)" \
    --tmpfs /tmp:rw,noexec,nosuid,mode=1777,size=8m \
    --mount "type=bind,source=$PWD/ump,target=/ump,readonly" \
    --mount "type=bind,source=$PWD/tools/release,target=/gate,readonly" \
    --mount "type=bind,source=$PWD/tools/local,target=/local,readonly" \
    --mount "type=bind,source=$PWD/tests/release,target=/tests,readonly" \
    -e PYTHONPATH=/gate:/local "$image" python -B -m unittest discover -v -s /tests
