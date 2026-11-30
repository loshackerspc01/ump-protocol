# Phase 2 audit and delivery report

## Phase 1 baseline

The audit started at `3edaf1a`, the head of [PR #1](https://github.com/loshackerspc01/ump-protocol/pull/1). At the start of Phase 2, `main` still pointed to `8a2e473`. The independent `feature/distributed-communication` branch builds on the open Phase 1 pull request and keeps its changes separate from `main`.

The original baseline passed 13 unit and contract tests and four HTTP integration tests in containers. The Phase 1 suite also verified the Registry outage behavior, replacement of the three long-running containers, and persistence of manifests, executions, artifacts, and events. The audit identified the synchronous handler, shared local security domain, PostgreSQL byte storage, and absence of broker delivery and versioned migrations as the constraints the 0.2 profile needed to address.

The published 0.1 schemas and HTTP routes remain usable. The 0.2 profile uses separate versioned schemas and routes. A one-shot PostgreSQL migration adds the new schemas to an existing 0.1 database without rewriting its executions.

## Architecture

```mermaid
flowchart LR
    Client[Container client] --> Runtime[Runtime HTTP API]
    Runtime --> Registry[Registry]
    Runtime --> PG[(PostgreSQL)]
    Planner[Orchestrator] --> Registry
    Planner --> PG
    PG --> Outbox[Outbox dispatcher]
    Outbox --> JS[(JetStream)]
    JS --> Workers[Extractor, Analyzer, Classifier, Aggregator]
    Workers --> JS
    JS --> Planner
    Workers --> Artifacts[Artifact Store]
    Planner --> Artifacts
    Client --> Artifacts
    Artifacts --> PG
    Artifacts --> S3[(Garage S3)]
```

| Container | Responsibilities |
| --- | --- |
| `runtime`, `orchestrator` | Authenticated workflow API, atomic planning, result validation, cancellation, deadlines, Registry reconciliation, and metrics |
| `registry` | Operator registration and deterministic version selection |
| `postgres`, `migrate` | Durable state, restricted database roles, checksummed SQL migrations |
| `nats`, `bus-init`, `outbox-dispatcher` | Persistent JetStream, authenticated topology, and confirmed outbox publication |
| `artifact-store`, `object-storage` | Scoped read and write grants, integrity, retention, and persistent S3 bytes |
| `extractor`, `analyzer`, `classifier`, `aggregator` | Four independent capabilities running the worker SDK |
| `echo` | Optional preapproved worker for manual capability registration and test fixtures |
| `secrets`, `mesh-init`, `tools` | One-shot secret provisioning and on-demand operator examples and tests |

The reference uses digest-pinned NATS 2.12.15, Garage 2.6.0, Python 3.11.18, and PostgreSQL 17.12. The distributed dependency lock adds `nats-py` 2.17.0 and `botocore` 1.44.15 with dependency hashes. Compose runs with private networks, generated credentials, restricted database grants, non-root users, read-only root filesystems, dropped Linux capabilities and resource caps.

## Sequence and states

```mermaid
sequenceDiagram
    participant O as Orchestrator
    participant DB as PostgreSQL
    participant J as JetStream
    participant A as Extractor
    participant S as Artifact Store
    participant B as Analyzer
    participant C as Classifier
    participant D as Aggregator
    O->>DB: Commit attempt, artifact grant, and outbox
    DB-->>J: Dispatcher publishes command after commit
    J->>A: Deliver pinned command
    A->>S: Write validated input artifact
    A->>J: Publish completion with reference
    J->>O: Deliver outcome
    O->>S: Check metadata, bytes, and contract
    O->>DB: Commit inbox and completion
    par Available Analyzer task
        J->>B: Deliver command with A reference
        B->>S: Fetch A and persist analysis
        B->>J: Publish completion
    and Available Classifier task
        J->>C: Deliver command with A reference
        C->>S: Fetch A and persist classification
        C->>J: Publish completion
    end
    O->>DB: Commit both verified outcomes and D command
    J->>D: Deliver command with both references
    D->>S: Persist consolidated JSON
    D->>J: Publish completion
    J->>O: Deliver outcome for final validation
```

| State | Valid next states and recovery |
| --- | --- |
| `PENDING` | `WAITING_DEPENDENCIES`, `WAITING_CAPABILITY`, `READY`, `FAILED`, `CANCELLED` |
| `WAITING_DEPENDENCIES` | `WAITING_CAPABILITY`, `READY`, `FAILED`, `CANCELLED`. Scheduling waits for every verified dependency |
| `WAITING_CAPABILITY` | `READY`, `FAILED`, `CANCELLED`. Registry reconciliation runs outside the scheduler locks |
| `READY` | `DISPATCHED`, `FAILED`, `CANCELLED`. Dispatch atomically commits the attempt, grant, and command |
| `DISPATCHED` | `RUNNING`, `VALIDATING`, `FAILED`, `TIMED_OUT`, `RETRY_SCHEDULED`, `DEAD_LETTERED`, `CANCELLED` |
| `RUNNING` | `VALIDATING`, `FAILED`, `TIMED_OUT`, `RETRY_SCHEDULED`, `DEAD_LETTERED`, `CANCELLED` |
| `VALIDATING` | `COMPLETED`, `FAILED`, `TIMED_OUT`, `RETRY_SCHEDULED`, `DEAD_LETTERED`, `CANCELLED`. Only a verified persisted object yields completion |
| `TIMED_OUT` | `RETRY_SCHEDULED`, `DEAD_LETTERED`, `CANCELLED` |
| `RETRY_SCHEDULED` | `READY`, `CANCELLED`. The persisted timer has exponential backoff and jitter |
| `COMPLETED`, `FAILED`, `CANCELLED`, `DEAD_LETTERED` | Terminal. Delayed results are recorded without altering state |

A valid completion can arrive before its start notification. A reordered start or progress event cannot roll the state back. Runtime retains the pinned version and records a new execution ID for each retry. The shared limit is eight dispatched or running attempts and 16 active workflows. Per-owner admission is capped at 30 workflows per minute. Workflow deadlines run independently of Registry availability.

## APIs, files, and execution

| Area | Files |
| --- | --- |
| Compatibility and specification | `spec/UMP-0.1.md`, `spec/UMP-0.2.md`, `spec/schemas/distributed/`, `spec/transport/JetStream-0.2.md`, `spec/events/`, `spec/artifacts/` |
| Runtime, Registry, transport, artifacts | `services/distributed/`, `services/artifacts/`, retained entry points in `services/runtime/` and `services/registry/` |
| Worker SDK and future ports | `services/workers/`, `src/ump/distributed.py`, `templates/worker/`, `docs/worker-sdk.md` |
| Infrastructure | `compose.distributed.yaml`, `infrastructure/docker/distributed.Dockerfile`, `infrastructure/docker/phase2/`, `requirements-distributed.*` |
| Examples and checks | `examples/distributed_demo.py`, `tests/distributed/`, `tests/test_distributed_contracts.py`, `.github/workflows/ci.yml` |
| Operating and design docs | `README.md`, `AGENTS.md`, `ROADMAP.md`, `docs/adr/0004-durable-distributed-execution.md` |

The Runtime exposes `POST /distributed/workflows`, `GET /distributed/workflows/{id}`, `POST /distributed/workflows/{id}/cancel`, and `GET /distributed/metrics`. Registry uses an operator token for `POST /distributed/manifests` and supports `GET /distributed/capabilities/{capability}` with an optional exact pin. Analyzer can call Extractor directly through the bounded `POST /direct` endpoint with a separate peer token and 0.2 execution envelopes. The direct call has no workflow authority.

```sh
ump() { docker compose -f compose.yaml -f compose.distributed.yaml "$@"; }
ump up --build -d --wait
ump run --build --rm tools python examples/distributed_demo.py demo
sh tests/distributed/run.sh
ump down
```

For manual capability admission, start the optional worker with `ump --profile extension up -d --wait echo`. Submit a task requesting `sample.echo`. The Runtime retains `WAITING_CAPABILITY` until the operator runs `ump run --build --rm tools python examples/distributed_demo.py register echo`. The Runtime reuses the existing compiled worker and requires no code or container change.

## Verification

The container demo yielded `{"category":"short","characters":27,"words":4}` with SHA-256 `14e6947db97517b6ab475cc7741e385d063ec70a6d875a268a3ce2bf62eb96b7`. Both parallel workers started before either created its output. Aggregator started only after both outcomes were committed.

The compatibility suite passed 16 unit and contract tests, four original HTTP integration tests, the original demo, and the 0.1 persistence check. The distributed suite runs four integration test groups and separate Compose and SQL fault scenarios. Its assertions cover exact version pins and incompatible graphs, real fan-out and fan-in, authorized artifact transfer, active and waiting cancellation, retry and timeout, dead-letter publication, malformed and duplicate results, out-of-order and stale events, cross-workflow denial, broker ACLs, manual registration, runtime and worker restart, pending outbox recovery, broker restart with durable work, corrupted S3 bytes, object-store replacement, controlled deletion, and accelerated retention expiry. It checks the runtime and PostgreSQL state rather than inferring recovery from process health. Local testing used Docker Desktop on ARM64 and an explicit test-only network override because the engine's automatic IPv4 pools were exhausted.

## Risks and Phase 3 preparation

- Credentials and network segmentation protect the single-node development topology. Encrypted transport, externally managed workload identities, credential rotation, and broker or storage high availability remain production work.
- The lockfile audit used pip-audit 2.10.1 and reported no known Python dependency vulnerabilities. Native libraries, OCI base layers, and container escape resistance were outside that scan.
- Logs, W3C trace propagation, and JSON metrics provide an integration surface for an observability stack. Deploying an OpenTelemetry collector, exporting spans, and long-term retention of database audit rows remain operational work.
- Worker attempts are at least once. Ready outputs can be replayed without recomputation. Guarded task transitions and the persistent inbox make repeated outcome application idempotent. Operators must account separately for external side effects and broker advisory exhaustion.
- `src/ump/distributed.py` defines the provisioner, factory, builder, validator, policy evaluator, image registry, and lifecycle manager ports. `src/ump/ports.py` retains the deployment controller port. Phase 2 verifies manual capability registration and resumed execution. Phase 3 can attach a policy-gated provisioner to capability events.
