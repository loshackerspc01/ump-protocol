#!/bin/sh
# Read Compose network names from stdin and write a scoped override to stdout.
set -efu
umask 077
cd -P "$(dirname "$0")/../.."
scratch=$(mktemp -d)
trap 'rm -r "$scratch"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cat >"$scratch/names"

networks=$(docker network ls -q)
: >"$scratch/docker"
if [ -n "$networks" ]; then
    docker network inspect --format '{{json .}}' $networks >"$scratch/docker"
fi
case "$(uname -s)" in
    Darwin) netstat -rn -f inet >"$scratch/route-table"; awk '/^[0-9]/ {print $1}' "$scratch/route-table" >"$scratch/routes" ;;
    Linux)
        ip -o -4 route show table all >"$scratch/route-table"
        awk '{
            destination = ($1 ~ /^[0-9]/ ? $1 : $2)
            device = ""
            for (i = 1; i < NF; i++) if ($i == "dev") device = $(i+1)
            if (destination ~ /^[0-9]/) print destination "\t" device
        }' "$scratch/route-table" >"$scratch/routes"
        ;;
    *) printf '%s\n' 'UMP checks host routes on macOS and Linux.' >&2; exit 1 ;;
esac

if [ -n "${UMP_NETWORK_PREVIOUS:-}" ] && [ -f "$UMP_NETWORK_PREVIOUS" ]; then
    cp "$UMP_NETWORK_PREVIOUS" "$scratch/saved.json"
fi
image=$(awk '/^FROM python:/ {print $2; exit}' infrastructure/docker/python.Dockerfile)
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
    --memory 128m --pids-limit 32 --user "$(id -u):$(id -g)" \
    --mount "type=bind,source=$PWD/tools/local,target=/tools,readonly" \
    --mount "type=bind,source=$scratch,target=/input,readonly" \
    "$image" python -B /tools/network_plan.py /input "${UMP_NETWORK_PROJECT:-}" "${UMP_SUBNET_POOL:-10.248.0.0/16}"
