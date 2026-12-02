# Adaptive Runtime

The [0.5 profile](../spec/UMP-0.5.md) adds an optional development stack to the existing Distributed, Factory, and Cognitive profiles. Docker Engine and Compose with `up --wait` are the host prerequisites.

## Reproduce the synthetic trial

```sh
sh tests/adaptive/run.sh
UMP_ADAPTIVE_OTEL_TEST=1 sh tests/adaptive/run.sh
```

Each command creates a temporary Compose project. The runner simulates an operator with the separate approval identity and uses only built-in fixtures. It observes three inputs, compares both procedures on three different inputs, approves the exact evaluation digest, verifies procedure and artifact reuse, stops the parallel analyzer to induce a failure, rejects the degraded experiment, and rolls back as the operator. Each arm runs sequentially with alternating order by pair. Each DAG can still run independent tasks concurrently.

The default regression models 1.5 seconds of extra work in the three synthetic analysis and classification workers so the same overlap is measurable amid runner latency. Runtime still measures actual durations and validates the real workflow and artifacts. The independent 10% improvement rule, quality checks and explicit approval remain in force. Use `UMP_ADAPTIVE_MEASURED=1 sh tests/adaptive/run.sh` to repeat the original workload without the test overlay. Its timing varies with the runner. Record both modes with their environment when comparing results.

Set `UMP_NETWORK_OVERRIDE` to a Compose IPAM overlay with unused subnets if Docker's default pool is exhausted. For persistent development, combine `compose.yaml`, `compose.distributed.yaml`, `compose.factory.yaml`, `compose.cognitive.yaml` and `compose.adaptive.yaml` using `--profile factory --profile cognitive --profile adaptive`. The layers reuse the same PostgreSQL, NATS, Runtime and Artifact Store. Add `compose.observability.yaml` and `--profile observability` for the local OTLP Collector. It receives synthetic traces on an isolated network, with no host port. [OTLP HTTP specification](https://opentelemetry.io/docs/specs/otlp/), [Collector Docker configuration](https://opentelemetry.io/docs/collector/install/docker/).

To inspect individual steps, run `tools python examples/adaptive_demo.py` with `bootstrap`, `baseline` and `experiment PROPOSAL_ID`. The `promote PROPOSAL_ID EXPERIMENT_ID` demo uses the separately mounted test operator credential. Production credentials and backend connectivity require a separate deployment review.

## Gateway and control plane

`ump.adaptive.AdaptiveClient` accesses `/v1/adaptive` with a scoped bearer token. OpenAPI is served under `/v1/adaptive/openapi.json`. The read and management routes are `runs`, `experiences`, `performance`, `recommendations`, `optimizations`, `experiments`, `procedures`, `promotions` and `events` with the applicable identifier or cursor. Use `experiences?source=cognitive` for owner-consented Phase 4 records. `events?stream=true` opens a bounded SSE stream. Use the returned sequence to resume. Synthetic run reports are verified and available through `runs/{id}/report`.

The isolated `adaptive-policy` service accepts `optimizations/{id}/promote` and `optimizations/{id}/rollback` on the same API prefix. Its operator must supply the evaluation ID, evidence hash, exact revision and a bounded reason code. The proposer, normal tenant client and validator cannot activate a procedure. The controller applies approvals only to the configured environment. Automatic promotion is disabled.

`UMP_ADAPTIVE_ENVIRONMENT` identifies the reference deployment cohort. Set it consistently across services when changing infrastructure. `UMP_ADAPTIVE_FIXTURE_CACHE=1` enables the synthetic artifact demonstration. It verifies current Registry binding signatures, environment, policy, owner, fixture and artifact digest. Expiry and rollback force a fresh execution. The regular profile starts with cache reuse disabled.

## Studio integration

Studio can combine the owner-scoped Adaptive API and event cursor with UMP's existing Registry, Runtime, Artifact Store and Factory endpoints. The response for each synthetic run includes its DAG, procedure revision and workflow and artifact references. Experiment responses include arm assignments, criteria and measured timings. Procedure history includes decisions and the active revision. Container-engine inspection remains an operator capability. The [architecture report](architecture/adaptive-runtime.md) explains verification and current limits.
