# Phase 1 audit and delivery report

## Initial state

The audit started at `8a2e473` on a clean `main` matching `origin/main`. The repository contained the experimental specification, roadmap, an in-process Python runtime, a trusted provisioning demo, eight unit tests, and host-Python CI. The Apache 2.0 license was already in place.

| Finding | Phase 1 change |
| --- | --- |
| Discovery, DAG scheduling, and provisioning shared mutable process state | Registry uses independent HTTP discovery. The existing DAG and fixture remain available in the local example |
| Manifests exposed Python-specific types and the event shape lacked formal validation | Portable Draft 2020-12 contracts specify versions, identifiers, artifact metadata, and terminal outcomes |
| A restart discarded manifests, artifacts, and executions | PostgreSQL retains the manifests, terminal execution state, results, and events |
| Repeated requests had no durable identity | Runtime compares requests by message ID and stores one terminal result for competing claims |
| CI and the README required host Python | Compose builds and runs the tests and demos in containers |
| The local fixture had no isolation boundary | The reference Runtime uses one bundled handler with a fixed manifest and has no dynamic execution or deployment path |

## Architecture and files

The client calls Runtime on the internal reference network. Runtime queries Registry over HTTP. Registry and Runtime connect to PostgreSQL on separate internal networks with separate database roles. The secrets container generates credentials into persistent private volumes and exits. The tools container runs the Compose demo and tests. All operational containers run as a non-root user with a read-only root filesystem, dropped Linux capabilities, disabled privilege escalation, and process, CPU, and memory limits.

| Files | Contents |
| --- | --- |
| `AGENTS.md`, `README.md`, `ROADMAP.md` | Development rules, operating commands, and phase plan |
| `spec/UMP-0.1.md`, `spec/schemas/`, `spec/transport/` | Protocol contracts, validation rules, and HTTP binding |
| `services/registry/`, `services/runtime/`, `services/*.py` | HTTP APIs, bounded discovery client, persistence, and contract validation |
| `src/ump/ports.py`, `src/ump/text.py` | Future adapter interfaces and shared normalizer |
| `.dockerignore`, `compose.yaml`, `infrastructure/docker/` | Container builds, health checks, credentials, networks, SQL grants, and data storage |
| `requirements.in`, `requirements.lock` | Direct requirements and complete version and hash locks |
| `examples/`, `tests/`, `.github/workflows/ci.yml` | Existing and new demos, contract and integration tests, and container CI |
| `docs/adr/` | Architecture, transaction, and event interoperability decisions |

The direct service dependencies are FastAPI 0.165.0, Uvicorn 0.55.0, Psycopg 3.3.9 with binary wheels, JSON Schema validator 4.26.0, and the RFC 3339 and URI format validators. OCI images use Python 3.11.18 and PostgreSQL 17.12, with versions and digests pinned in the Dockerfiles. Registry and Runtime use the same application image target and separate startup commands.

## Verification

The baseline suite passed all eight original tests in the pinned Python image. The original demo provisioned the word-count fixture once, returned three words on both runs, and produced four completion events.

The Phase 1 suite passed on Docker Desktop 4.100.1 with Docker Engine 29.9.3 and Compose 5.7.1 on Linux ARM64. It covers 13 unit and contract tests, four HTTP integration tests, the original demo, a Registry outage, full container replacement, and SQL assertions. During the outage, Runtime rejected new requests that needed discovery and replayed a committed result. The persistence check recovered a registered manifest, the original execution response and replay, and an artifact with the same checksum. The SQL check verified the matching terminal events and the restricted application database roles. The Compose demo retrieved the result `UMP connects services` and validated its digest.

Use `docker compose up --build -d --wait` to start, `docker compose run --build --rm tools python examples/container_demo.py` to run a request, `sh tests/integration/run.sh` to verify, and `docker compose down` to stop while keeping development data. [Operating guide](../../README.md).

## Risks and remaining work

- Runtime clients on the reference network share access to execution results. This profile uses plaintext internal HTTP and lacks per-client artifact authorization. Use trusted development inputs and clients.
- Database grants isolate the roles but PostgreSQL remains a single failure domain. The first schema initializes on a new volume. Schema migrations, backups, secret rotation, and automated retention remain pending.
- The Python dependency audit with `pip-audit 2.10.1` reported no known vulnerabilities in the lockfile at verification time. Operating-system layers, bundled native libraries, and container escape resistance were outside that scan.
- Runtime journals events in PostgreSQL. Broker publication, durable multi-task scheduling, remote microservice execution, and external artifact storage remain pending. Transport, storage, and deployment have interfaces for future adapters.
- Dynamic generation, untrusted code execution, lifecycle authorization, and production observability remain later phases.

Start Phase 2 by adding JetStream publication from a transactional outbox. Then verify duplicate delivery, authorize external artifact references, and run a durable workflow across independently containerized capabilities.
