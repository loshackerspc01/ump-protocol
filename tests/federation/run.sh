#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
topology=${1:-three}
case "$topology" in two) instances=ab ;; three) instances=abc ;; *) exit 2 ;; esac
scratch=$(mktemp -d)
chmod 700 "$scratch"
tag=$(basename "$scratch" | tr -cd '[:alnum:]' | tr '[:upper:]' '[:lower:]')
export UMP_FED_NETWORK="ump-federation-$tag"
export UMP_STUDIO_PORT=${UMP_STUDIO_PORT:-18077} UMP_STUDIO_COGNITIVE=1
export UMP_COGNITIVE_FACTORY=0
prefix=${UMP_FED_TEST_RANGE:-198.19}
pki=python:3.11.18-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1

compose() {
    lane=$1
    shift
    case "$lane/$topology" in
        a/*) set -- -f compose.factory.yaml -f compose.cognitive.yaml -f compose.federation-cognitive.yaml -f compose.studio.yaml -f compose.federation-studio.yaml -f tests/studio/compose.tests.yaml \
                   --profile factory --profile cognitive --profile studio --profile federation-origin "$@" ;;
        b/two) set -- --profile federation-classifier --profile federation-analyzer "$@" ;;
        b/three) set -- --profile federation-classifier "$@" ;;
        c/three) set -- --profile federation-analyzer "$@" ;;
    esac
    UMP_FED_CONFIG="$scratch/$lane" UMP_FED_HOST="ump-$tag-$lane-edge" \
        docker compose -p "ump7-$tag-$lane" -f compose.yaml -f compose.distributed.yaml \
        -f compose.federation.yaml -f "tests/federation/local-tools.yaml" -f "$scratch/$lane.yaml" "$@"
}

tools() {
    lane=$1
    shift
    compose "$lane" run --no-deps --rm -T tools python examples/federation_demo.py "$@"
}

cleanup() {
    rc=$?
    trap - EXIT
    for lane in $(printf '%s' "$instances" | fold -w1); do
        if [ -f "$scratch/$lane.yaml" ]; then
            if [ "$rc" -ne 0 ]; then compose "$lane" logs --no-color --tail 25 >&2 || true; fi
            compose "$lane" --profile tools down -v --remove-orphans || rc=1
        fi
    done
    if docker network inspect "$UMP_FED_NETWORK" >/dev/null 2>&1; then
        docker network rm "$UMP_FED_NETWORK" >/dev/null || rc=1
    fi
    for image in app mesh-init secrets postgres nats object-storage tools studio-web studio-tests; do
        docker image rm "ump7-test-$tag:$image" >/dev/null 2>&1 || true
    done
    rm -r "$scratch"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

docker run --rm --network none --user "$(id -u):$(id -g)" -v "$PWD/tests/federation/pki.py:/pki.py:ro" \
    -v "$scratch:/pki" "$pki" python /pki.py /pki "$tag" "$prefix" "$topology"
docker network create --internal --subnet "$prefix.23.0/27" "$UMP_FED_NETWORK" >/dev/null
compose a build registry mesh-init secrets postgres nats object-storage tools studio-web
for lane in $(printf '%s' "$instances" | fold -w1); do
    if [ "$lane" = a ]; then
        compose a up -d --no-build --wait --wait-timeout 180 \
            federation federation-edge federation-peer fed-proxy-classifier fed-proxy-analyzer \
            orchestrator outbox-dispatcher extractor analyzer classifier aggregator normalizer cognitive studio-web studio-api
    else
        case "$lane/$topology" in
            b/two) set -- fed-export-classifier fed-export-analyzer ;;
            b/three) set -- fed-export-classifier ;;
            c/three) set -- fed-export-analyzer ;;
        esac
        compose "$lane" up -d --no-build --wait --wait-timeout 150 \
            federation federation-edge federation-peer runtime orchestrator outbox-dispatcher "$@"
    fi
    tools "$lane" bootstrap "$lane" "$topology"
done

compose a run --no-deps --rm -T tools python -m unittest discover -s tests/federation -p "test_*.py" -v
tools a discover "$topology"
compose a exec -T federation-peer python - gateway < tests/federation/probe.py
if [ "$topology" = three ]; then
    fingerprint=$(compose c exec -T federation-peer python -c 'from services.federation.model import own; print(own()["public_identity"])')
    compose b exec -T federation-peer python - denied "ump-$tag-c-edge" "$fingerprint" ump-c < tests/federation/probe.py
fi
tools a baseline
tools a sandbox
run=$(tools a submit)
tools a verify "$run" "$topology"
for lane in $(printf '%s' "$instances" | fold -w1); do
    container=$(compose "$lane" ps -q federation-peer)
    docker stats --no-stream --format '{{.Name}} cpu={{.CPUPerc}} memory={{.MemUsage}}' "$container"
done
if [ "$topology" = three ]; then
    receiver=$(compose b ps --status running -q federation-edge)
    coordinator=$(compose a ps --status running -q federation-peer)
    test -n "$receiver" && test -n "$coordinator"
    docker container stop --time=1 "$receiver" >/dev/null
    interrupted=$(tools a partition)
    docker container restart --time=1 "$coordinator" >/dev/null
    docker container start "$receiver" >/dev/null
    tools a verify "${interrupted%:*}" "$topology" "${interrupted#*:}"
    tools a throughput
fi

browser_status=0
if [ "${UMP_FED_SKIP_BROWSER:-0}" != 1 ]; then
    proof=${UMP_FED_REPORT_DIR:-$(mktemp -d)}
    mkdir -p "$proof"
    workflow=$(tools a workflow "$run")
    compose a build studio-tests
    name="ump7-$tag-browser"
    compose a run --no-deps -T --name "$name" -e "UMP_FED_TEST_WORKFLOW=$workflow" \
        studio-tests npx playwright test --grep '@federation' || browser_status=$?
    docker cp "$name:/proof/." "$proof"
    docker container rm -f "$name" >/dev/null
    printf '%s\n' "Federation proof directory: $proof"
fi

original=$(compose a exec -T federation-peer python -c 'from services.federation.model import own; print(own()["public_identity"])')
fingerprint=$(compose b exec -T federation-peer python -c 'from services.federation.model import own; print(own()["public_identity"])')
tools b rotate 0000000000000000000000000000000000000000000000000000000000000000
compose a exec -T federation-peer python - denied "ump-$tag-b-edge" "$fingerprint" ump-b < tests/federation/probe.py
tools b rotate "$original"
tools a discover "$topology"
tools b revoke-origin
compose a exec -T federation-peer python - denied "ump-$tag-b-edge" "$fingerprint" ump-b < tests/federation/probe.py
tools a revoke-target
tools a discover-revoked
[ "$browser_status" = 0 ]
