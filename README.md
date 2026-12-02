# UMP — Universal Microservice Protocol

UMP is an experimental interoperability protocol for discovering and composing services. The [0.1 draft](spec/UMP-0.1.md) defines the contracts. This repository also provides a container-native development reference.

The [architecture overview](docs/architecture/overview.md) maps the implemented profiles and their trust boundaries. The [final audit](docs/audits/final-audit.md) records verified behavior and the open UMP 1.0 release gates.

## Start UMP on this computer

```sh
./ump doctor
./ump start
./ump status
./ump open
```

The default `full` profile includes Studio, the distributed runtime, Cognitive, Factory and Adaptive. Select `./ump start --profile studio` or `./ump start --profile ai` for a smaller deployment. Studio binds to loopback. Use the role-specific credentials generated for this project. See the [local operator guide](docs/local-operator.md) for sign-in, lifecycle commands, synthetic workflows and troubleshooting.

## Run the Kubernetes reference

The optional Phase 8 lab installs UMP with Helm and exercises Runtime replicas, JetStream recovery, persistent artifacts and Studio's live inventory. It runs on a disposable K3s node inside Docker.

```sh
sh tests/infrastructure/run.sh
```

See the [installation guide](docs/production/kubernetes.md), [operations runbooks](docs/production/operations.md), [verification report](docs/production/verification.md), and [deployment contract notes](spec/UMP-0.8.md).

## Run a federated workflow

The optional 0.7 profile uses direct mTLS trust to discover and compose explicitly approved capabilities across independently running instances. The Compose harness exercises remote execution, transfers, partition recovery and the Studio console.

```sh
sh tests/federation/run.sh three
```

See the [0.7 profile](spec/UMP-0.7.md), [operator guide](docs/federation.md), and [verification report](docs/architecture/distributed-federation.md).

## Open UMP Studio

Use the optional Studio Compose profile for system topology, a visual DAG editor, execution monitoring and Factory review. It includes a separate Figma-based demonstration. See the [Studio guide](docs/studio.md), [0.6 profile](spec/UMP-0.6.md) and [verification and screenshots](docs/architecture/studio.md).

## Benchmark an adaptive workflow

The optional Adaptive Runtime profiles prior executions, compares a candidate on a holdout, and records operator promotion and rollback. Run `sh tests/adaptive/run.sh` in Docker. See the [configuration and API guide](docs/adaptive.md), [0.5 profile](spec/UMP-0.5.md) and [verification report](docs/architecture/adaptive-runtime.md).

## Run a cognitive request

The optional Cognitive Core accepts a text request, validates a plan against approved capabilities, delegates execution to Runtime, and checks the returned artifacts. Run the containerized deterministic demonstration with `sh tests/cognitive/run.sh`. The [configuration guide](docs/cognitive.md) covers the SDK, a real local Ollama model, and the optional MCP and A2A adapters. See the [0.4 profile](spec/UMP-0.4.md) and [verification report](docs/architecture/ai-cognitive-integration.md).

## Provision an approved service

The optional Factory profile provisions repository-owned templates through a private OCI registry, independent validation and human approval. The demo resumes a workflow waiting for a statistical analyzer, writes its output to the Artifact Store and reuses the approved capability on a later run.

See [Factory setup, review, deployment and rollback](docs/factory.md), the [0.3 profile](spec/UMP-0.3.md) and [security controls](SECURITY.md).

## Start the distributed reference

Use Docker Engine and Compose with support for `up --wait`. The distributed profile uses the 0.2 contracts alongside the 0.1 HTTP profile.

```sh
ump() { docker compose -f compose.yaml -f compose.distributed.yaml "$@"; }
ump up --build -d --wait
ump run --build --rm tools python examples/distributed_demo.py demo
ump down
```

The demo registers the four approved manifests and runs Extractor → Analyzer and Classifier → Aggregator. It prints the verified result and artifact digest. Use `distributed_demo.py register`, `submit`, `status WORKFLOW_ID`, and `result WORKFLOW_ID` to run the steps individually. The [architecture report](docs/architecture/distributed-communication.md) describes the workflow API, fault scenarios, and service boundaries. See the [worker guide](docs/worker-sdk.md) to add a service.

```sh
sh tests/distributed/run.sh
```

The distributed test runner creates a disposable Compose project. On an engine whose automatic network pool is exhausted, supply a local `UMP_NETWORK_OVERRIDE` Compose file with unused IPAM subnets for the existing networks. Keep the volume set when stopping the development project to retain PostgreSQL, JetStream, and S3 data.

## Start and run a 0.1 request

Use Docker Engine with the Docker Compose plugin that supports `up --wait`. Docker Desktop includes both. The development reference needs no host language or database installation.

```sh
docker compose up --build -d --wait
docker compose ps -a
docker compose run --build --rm tools python examples/container_demo.py
```

Registry seeds the `text.normalize` manifest at startup. Runtime discovers the manifest, normalizes the demo text and commits the verified result and terminal event to PostgreSQL. The demo retrieves the artifact and verifies its SHA-256 checksum. The services use internal Compose networks. The `tools` container runs API clients on the shared application network.

| Service | Role |
| --- | --- |
| `registry` | Manifest registration and capability discovery |
| `runtime` | Synchronous execution and result retrieval for the bundled normalizer |
| `postgres` | Registry and Runtime storage with restricted database roles |
| `secrets` | One-shot initialization of private credential volumes |
| `tools` | On-demand tests and examples |

The [HTTP binding](spec/transport/HTTP-0.1.md) describes the APIs. The [architecture and audit report](docs/architecture/container-native-foundation.md) records Phase 1 coverage and known limitations.

## Test and stop

```sh
sh tests/integration/run.sh
docker compose down
```

The suite uses a separate Compose project with disposable volumes. It runs the unit and contract tests, the original in-process DAG demo, HTTP integration tests, and a container replacement and persistence check. GitHub Actions runs the same suite.

`docker compose down` retains the development database and credentials. To reset the project, use `docker compose down -v` to delete its database and credential volumes together.

For contributions, review [CONTRIBUTING.md](CONTRIBUTING.md) and [the enhancement proposal process](proposals/README.md). See [governance](GOVERNANCE.md), [support](SUPPORT.md), and the [roadmap](ROADMAP.md). UMP is licensed under the [Apache License 2.0](LICENSE).
