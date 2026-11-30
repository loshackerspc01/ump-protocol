# UMP — Universal Microservice Protocol

UMP is an experimental interoperability protocol for discovering and composing services. The [0.1 draft](spec/UMP-0.1.md) defines the contracts. This repository also provides a container-native development reference.

## Start and run a request

Use Docker Engine with the Docker Compose v2 plugin or a newer compatible version. Docker Desktop includes both. The development reference needs no host language or database installation.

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

The [roadmap](ROADMAP.md) tracks distributed workflows and deployment. UMP is licensed under the [Apache License 2.0](LICENSE).
