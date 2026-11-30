#!/bin/sh
# Trusted local Docker adapter. All policy decisions occur in the isolated controller.
set -efu
cd "$(dirname "$0")/.."
project=${UMP_PROJECT:-ump-factory}
case "$project" in ''|*[!a-z0-9-]*|-*) exit 2 ;; esac

compose() {
    if [ -n "${UMP_NETWORK_OVERRIDE:-}" ]; then
        set -- -f "$UMP_NETWORK_OVERRIDE" "$@"
    fi
    docker compose -p "$project" -f compose.yaml -f compose.distributed.yaml -f compose.factory.yaml --profile factory "$@"
}
tool() { compose run --rm --no-deps -T tools "$@"; }
builder() { compose run --rm --no-deps -T builder python -m services.factory.builder "$@"; }
operator() { tool python -m services.factory.operator "$@"; }

action=$1
id=$2
shift 2
case "$id" in ''|*[!0-9a-f-]*) exit 2 ;; esac
[ "${#id}" -eq 36 ]

# Exact limits come from budget trusted-template/1 and are independently inspected.
restricted() {
    docker run -d --pull never --user 999:999 --read-only --cap-drop ALL \
        --security-opt no-new-privileges:true --cpus 0.5 --memory 192m --pids-limit 32 \
        --ipc private --cgroupns private --tmpfs /tmp:rw,noexec,nosuid,size=8m --label "org.ump.project=$project" "$@"
}

verify_image() {
    actual=$1
    [ "$actual" = "$config" ] || [ "$actual" = "$manifest" ]
}

find_image() {
    for id in "$manifest" "$config"; do
        if actual=$(docker image inspect "$id" --format '{{.Id}}' 2>/dev/null); then
            verify_image "$actual"
            printf '%s\n' "$actual"
            return
        fi
    done
    return 1
}

sdk_pin() {
    live=$(compose ps -q factory)
    [ -n "$live" ]
    sdk=$(docker inspect --type container "$live" --format '{{.Image}}')
    sdk_ref="$project-factory:latest"
    [ "$(docker image inspect "$sdk_ref" --format '{{.Id}}')" = "$sdk" ]
}

case "$action" in
    build)
        sdk_pin
        docker image save "$sdk_ref" | builder build "$id" "$sdk"
        ;;
    validate)
        expected=${1:-}
        sdk_pin
        plan=$(docker image save "$sdk_ref" | compose run --rm --no-deps -T validator \
            python -m services.factory.validator preflight "$id" "$sdk")
        set -- $plan
        [ "$#" -eq 2 ]
        config=$1
        manifest=$2
        [ -z "$expected" ] || [ "$config" = "$expected" ]
        builder export "$id" | docker image load
        image=$(find_image)
        name="$project-factory-validation"
        if docker inspect --type container "$name" >/dev/null 2>&1; then
            exit 1
        fi
        trap 'if docker inspect --type container "$name" >/dev/null 2>&1; then docker container rm -f "$name" >/dev/null; fi' EXIT
        trap 'exit 130' INT
        trap 'exit 143' TERM
        restricted --name "$name" --network "${project}_factory-test" \
            --network-alias factory-validation-target -e UMP_VALIDATE_ONLY=1 "$image"
        docker inspect --type container "$name" | compose run --rm --no-deps -T validator python -m services.factory.validator "$id"
        ;;
    approve|deny)
        operator "$action" "$id" "$1"
        ;;
    deploy)
        plan=$(operator claim "$id")
        set -- $plan
        [ "$#" -eq 5 ]
        service=$1
        config=$2
        manifest=$3
        state=$4
        claimed_container=$5
        name="$project-factory-$service"
        if [ "$state" = READY ]; then
            [ "$(docker inspect --type container "$name" --format '{{.Id}}')" = "$claimed_container" ]
            [ "$(docker inspect --type container "$name" --format '{{.State.Running}}')" = true ]
        fi
        if ! docker inspect --type container "$name" >/dev/null 2>&1; then
            builder export-approved "$id" | docker image load
            image=$(find_image)
            restricted --name "$name" --network "${project}_bus" --network-alias "factory-$service" \
                --label "org.ump.service=$service" \
                --mount "type=volume,source=${project}_p3-$service,target=/run/ump/identity,readonly" "$image"
        fi
        verify_image "$(docker inspect --type container "$name" --format '{{.Image}}')"
        if [ "$(docker inspect --type container "$name" --format '{{.State.Running}}')" != true ]; then
            docker start "$name"
        fi
        connected=$(docker inspect --type container "$name" --format "{{if index .NetworkSettings.Networks \"${project}_artifacts\"}}yes{{end}}")
        if [ "$connected" != yes ]; then
            docker network connect --alias "factory-$service" "${project}_artifacts" "$name"
        fi
        docker inspect --type container "$name" | operator confirm "$id"
        ;;
    revoke|rollback|quarantine|retire)
        service=$(operator "$action" "$id")
        name="$project-factory-$service"
        if docker inspect --type container "$name" >/dev/null 2>&1; then
            docker container rm -f "$name"
        fi
        ;;
    *) exit 2 ;;
esac
