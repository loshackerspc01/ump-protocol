# Phase 5 verification and architecture

## Audit of prior profiles

The adaptive branch starts at `f60abb3`, the reviewed Phase 4 head in the stacked series. Local verification on Docker Desktop 29.10.1, Linux ARM64 containers, ran the four earlier profiles before evaluating Phase 5.

| Profile | Containerized evidence | Remaining boundary |
| --- | --- | --- |
| 0.1 | 16 unit and 4 integration tests passed, including persistence | Development basis |
| 0.2 | 4 integration tests passed plus restart, version pinning, broker and artifact probes | Development NATS and object storage topology |
| 0.3 | 6 tests plus the trusted OCI lifecycle passed | Untrusted code isolation and native vulnerability scanning still pending |
| 0.4 | 16 tests, trusted Factory integration, restart, bounded replanning and procedure reuse passed. Ollama completed the level B run with 94 input and 8 output tokens. | Provider HTTPS live verification, external-client interoperability and level C remain pending |

## Components and authority

```mermaid
flowchart LR
  Tenant[Scoped tenant] --> Gateway[Adaptive gateway and coordinator]
  Gateway --> Registry[UMP Registry]
  Gateway --> Runtime[UMP Runtime]
  Runtime --> Store[UMP Artifact Store]
  Runtime --> DB[(Committed workflow, attempt, and outbox rows)]
  Cognitive[Cognitive Core] --> Episodes[(Consented episodes)]
  Episodes --> Read[Read-through evidence projection]
  DB --> Read
  DB --> Transport[JetStream wake-ups]
  Transport --> Gateway
  Read --> Gateway
  Read --> Validator[Independent optimization validator]
  Store --> Validator
  Validator --> Evaluation[(Immutable evaluation)]
  Operator[Separate operator] --> Policy[Promotion and rollback controller]
  Evaluation --> Policy
  Policy --> Pointer[(Owner activation and audit)]
  Pointer --> Gateway
  Gateway -. Synthetic OTLP .-> Collector[Optional Collector]
```

`services/adaptive` contains the proposer and scheduler, cohort analysis, failure classification, artifact reuse, validator, policy controller and optional OTLP exporter. `infrastructure/docker/phase5/0005.sql` creates a schema, role-scoped projection, proposals, experiment arms, independent evaluations, activation pointers, decisions and an audit ledger. `compose.adaptive.yaml` starts three separate authority services and one trusted serial comparator worker. `compose.observability.yaml` adds a local pinned Collector. `src/ump/adaptive.py` provides the scoped client and extension ports for Studio and other consumers. `spec/schemas/adaptive` defines run, experiment, performance, report, operator and event contracts. The [profile specification](../../spec/UMP-0.5.md) describes the lifecycle. The [setup guide](../adaptive.md) documents scope and API use.

```mermaid
sequenceDiagram
  participant T as Tenant
  participant A as Adaptive gateway
  participant R as Runtime
  participant V as Independent validator
  participant P as Operator policy
  T->>A: Record synthetic baseline observations
  A->>R: Submit exact serial DAGs
  R-->>A: Reconcile committed receipts and artifact references
  T->>A: Request a candidate and paired holdout experiment
  A->>R: Execute baseline and candidate with bounded admission
  V->>R: Read committed timings through the telemetry projection
  V->>V: Verify the output oracle, exact bindings and thresholds
  P->>P: Bind approval to candidate revision, environment and evidence hash
  T->>A: Submit a new synthetic input using the active revision
  A->>R: Execute the promoted DAG
  R-->>A: Persist the controlled analyzer timeout
  A-->>T: Suspend candidate selection
  P->>P: Roll back to the immutable baseline
  A->>R: Execute future runs under restored baseline
```

The collector uses the database clock for the Runtime-accepted start event and committed end. It derives total and per-task latency, queue time, outcome, retry and artifact references. A bound SQL test changes a worker's reported start time in a transaction and checks that the profile stays unchanged. Synthetic traces reuse W3C trace IDs and are exported asynchronously outside the workflow transaction, over OTLP/HTTP. The Collector received workflow and task spans in the local experiment. Phase 4 episodes remain in place and disappear from the adaptive view when the owner deletes them.

## Selection, recovery and reuse

Experiences used by the proposal are distinct synthetic observations, with checksum-verified reports that agree with an independent arithmetic oracle. The optimizer proposes one allowlisted transform. Its serial workflow requires an explicit label gate before running the statistics worker. The candidate binds an existing pure statistics worker to the normalized source only. Classification and statistics can then execute independently and the report joins both. The independent validator verifies the exact eligible DAGs, unique holdout fixtures, pinned binding contracts, matching outputs, retry limits and the latency threshold. The operator binds promotion to a SHA-256 digest of that evaluation.

The selector filters by exact binding and independent authorization before ranking. It uses a minimum of three samples and 99% success, then weights success at 0.8 and normalized latency at 0.2. Fallback ordering is deterministic. Profiles separate service identity, semantic version, environment and synthetic cohort. The API reports limited confidence below 20 samples, omits p99 below 100 timings, and preserves missing measurements as null.

Rollback is scoped to future executions. An authoritative timeout of an active trial suspends its candidate. A degraded holdout must pass every criterion before promotion and is rejected when quality fails. The operator restores the immutable baseline. Revoked versions cannot be reactivated through another recommendation with the same blueprint. Existing workflow bindings, artifact objects and audit stay available under their own policies.

The optional cache is for the known synthetic fixture catalog. It checks owner, plan revision, environment, policy, binding signature, fixture, expiry and artifact bytes. It reports the original workflow and `recomputed=false`. Rollback or a changed plan invalidates the hit. Static development images lack Registry attestations, so the reference does not extend this cache to user documents or arbitrary services.

## Measured trial

Recorded local execution with the Collector enabled, three independent holdout pairs. Median total duration comes from Runtime timestamps. The preliminary observations were separate from these fixtures.

| Arm | Individual duration (ms) | Median (ms) | Verified success | Retries |
| --- | --- | ---: | ---: | ---: |
| Sequential baseline | 2961, 2817, 2816 | 2817 | 3/3 | 0 |
| Parallel candidate | 1797, 1789, 1769 | 1789 | 3/3 | 0 |

The median decreased **36.49%** in this run. A database assertion observed real overlap only in the candidate. The candidate passed seven evaluation criteria and its report digest was promoted exactly once. A new request used revision 2, and an identical authorized fixture reused its original artifact. Stopping the analyzer produced `SERVICE_TIMEOUT`, suspended selection and created a rollback candidate for operator action. A new request after rollback ran revision 1 with a freshly computed result. A separate run of the same three holdout inputs with the adaptive services stopped completed in 2689, 2701, and 2895 ms, with median 2701 ms. This measurement confirms the standalone path. Promotion was manual. A fully automatic preauthorized configuration is pending.

The adaptive services have 1 CPU and a 256 MiB memory limit each in Compose. The optional Collector has 0.5 CPU and 128 MiB. These are configuration ceilings. Per-attempt CPU, memory, network and monetary costs were unavailable and are represented as unknown. No provider or paid service is invoked by this benchmark. The staged worker delays deliberately expose concurrency. Three synthetic pairs measure this reference scenario with limited confidence and do not predict production results.

## Threat model and remaining work

| Threat | Reference control | Remaining verification |
| --- | --- | --- |
| Metrics or evidence poisoning | Independently timed Runtime receipts, verified artifact digest and holdout oracle, no metric POST endpoint | Host and infrastructure attestations |
| Self-approval or privilege expansion | Separate DB write privileges, read-only validation credential, protected policy network and actor | Federation, encrypted transport and service attestation |
| Tenant data exposure or stale evidence | Owner-scoped API and read-through consent, opt-in synthetic cache with revalidation and expiration | Production storage isolation, physical purging of expired synthetic audit data, and general artifact cache invalidation |
| Replay and reordered deliveries | Stable workflow IDs, persistent experiment arms and idempotent reconciliation against committed state | Expanded outage and high-volume replay benchmarks |
| Unbounded experiments and looping | Bounded fixture catalog, deadlines, one experiment per owner, quotas and exact transform allowlist | General workload scheduling, canaries, production shadow and resource isolation tests |
| Unauthorized service creation | Registry exact binding lookup, existing Factory role and approval boundaries | Adaptive generation recommendations and automated lifecycle orchestration |
| Resource and dependency risk | Restricted OCI services, internal networks, fixed images and existing lockfiles | New native image CVE scan and per-attempt resource accounting |

Implemented audit events are enumerated in `adaptive-event.json`. Producers are the coordinator, validator and policy controller. They can be consumed through a scoped timeline or constrained internal JetStream projection. The bus carries sanitized identifiers and has its existing two-day retention. Advanced recommendation classes for deprecation, capacity creation, resource adjustment, generalized cost optimization and multivariate scheduling remain extension points. Automatic promotion, arbitrary DAG rewrites, integration with production shadow or canary workloads, remote telemetry, multi-tenant production controls and production A4/A5 remain pending.

Phase 6 can use the existing Gateway resources and SSE cursor together with authorized Registry, Runtime, Factory and Artifact Store APIs. The 0.5 profile makes task and workflow identities, DAG edges, procedure revisions, decisions, evidence and rollback history inspectable without a new graphical application.
