# Local UMP operation

Use Docker Engine, Docker Compose with `up --wait`, and the host route tools included in macOS or provided by `iproute2` on Linux. From this checkout, run `./ump doctor`, then `./ump start`. The project is named `ump-local`. The default `full` profile starts PostgreSQL, JetStream, Artifact Store, Registry, distributed Runtime, the trusted Factory profile, Cognitive, Adaptive and Studio. The interface is intended for development on a trusted workstation.

| Command | Action |
| --- | --- |
| `./ump doctor` | Checks Docker, available storage, private network assignments and TLS connectivity to GitHub |
| `./ump start` | Builds the local images, waits for health checks and registers the bundled worker manifests on the first startup |
| `./ump status` | Shows the project services, started or stopped workers and the active Studio URL |
| `./ump stop` | Stops the project and its running Factory workers while retaining state |
| `./ump restart` | Performs a stop and health-checked start, keeping the same data |
| `./ump logs studio-web` | Prints up to 100 recent lines for the selected service. Omit the service to see project logs |
| `./ump open` | Checks the loopback Studio URL and opens it in the host browser |

An optional `UMP_STUDIO_PORT` setting applies on start and is saved for later use. The default is `8076`. `/operate` uses the running APIs and requires authentication. `/demo` displays fixtures separately. Read the development credentials from this local container in a private terminal and paste one into Studio.

```sh
docker exec ump-local-studio-api-1 cat /run/ump/studio/developer-a.http
```

The same directory contains `viewer-b.http` for read-only access and `approver-a.http` for explicit Factory decisions. Treat credentials as secrets and use the development interfaces only from this workstation. [Studio roles and workflow builder](studio.md).

## Select an installation profile

`./ump start --profile studio` starts the distributed Core and Studio. `./ump start --profile ai` includes Cognitive Core and its deterministic provider. `./ump start --profile full` includes Factory and Adaptive. The CLI remembers the selected profile. A profile change stops the previous services and preserves their volumes. Complete active workflows before switching. For a separate disposable project, set `UMP_LOCAL_PROJECT` and a free `UMP_STUDIO_PORT`.

Use `./ump version` to identify the checkout, `./ump test` for the release-tools test suite and `./ump cleanup --dry-run` to inspect owned resources. [Maintenance and recovery](operations/maintenance.md).

## Run and verify a workflow

Use the Compose tools container for the distributed example. It submits a synthetic DAG, reads the persisted result and verifies its size and SHA-256 checksum.

```sh
ump_tools() {
  docker compose -p ump-local -f compose.yaml -f compose.distributed.yaml \
    -f compose.factory.yaml -f compose.cognitive.yaml -f compose.adaptive.yaml \
    -f compose.studio.yaml -f .ump-local/networks.json \
    --profile factory --profile cognitive --profile adaptive --profile studio \
    run --no-deps --rm -T tools "$@"
}
ump_tools python examples/distributed_demo.py demo
```

The demo should report category `short`, 27 characters and four words. In Studio, use registered capabilities to build and validate a DAG, then inspect the workflow and artifact in the same authenticated workspace. [Distributed workflow](architecture/distributed-communication.md).

Factory can build and validate the repository-owned statistics template in a separate restricted container. Deployment needs explicit approval for an exact digest and a local operator action. The approved worker registers a capability and the waiting workflow resumes through the existing Runtime. Review and deploy through the [Factory operator guide](factory.md) using `UMP_PROJECT=ump-local` and an absolute `UMP_NETWORK_OVERRIDE` that points to `.ump-local/networks.json`.

Cognitive starts with the deterministic provider and serves the consent-scoped memory and planning APIs. An optional real local or external provider uses its own Compose overlay and configuration. Adaptive experiments use explicit requests and independent evaluation. Promotion requires a separate decision. [Cognitive providers and memory](cognitive.md) · [Adaptive operations](adaptive.md).

## Local networks and connectivity

The CLI computes a private /27 for each network from `10.248.0.0/16`. It checks host routes and Docker IPAM before allocation. It stores the assignments under `.ump-local` and checks ownership before acting on the project. Set `UMP_SUBNET_POOL` to an available RFC 1918 CIDR when another service or a VPN uses that range. Existing project networks are retained during stop and restart. Keep them with the checkout and volumes.

The network planner also supports isolated test runners that accept `UMP_NETWORK_OVERRIDE`. Generate a temporary plan from the relevant Compose files and run one suite at a time. For example, for the distributed suite:

```sh
scratch=$(mktemp -d)
docker compose -f compose.yaml -f compose.distributed.yaml \
  -f tests/distributed/compose.test.yaml --profile '*' config --networks >"$scratch/names"
sh tools/local/plan.sh <"$scratch/names" >"$scratch/networks.json"
UMP_NETWORK_OVERRIDE="$scratch/networks.json" sh tests/distributed/run.sh
```

The planner reads current network assignments. Docker will refuse an overlap if another project claims the same subnet before creation. Generate a fresh plan for the next isolated test. `./ump doctor` reports Docker capacity and checks `github.com` and `api.github.com` with certificate verification enabled. A failure before DNS resolution, a connection timeout and a TLS certificate error warrant separate checks. Retry over the current connection and consult its DNS and certificate configuration. Existing local containers can run from cached images during a GitHub interruption.
