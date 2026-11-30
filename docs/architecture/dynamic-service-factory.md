# Phase 3 audit and delivery report

## Baseline

The audit started at `6b5ca1b` in the open [Phase 2 PR](https://github.com/loshackerspc01/ump-protocol/pull/2). `main` remained at `8a2e473`, and [Phase 1](https://github.com/loshackerspc01/ump-protocol/pull/1) was also open. The independent branch is stacked on Phase 2. The local baseline passed 16 unit and contract tests, four Phase 1 HTTP tests, and four Phase 2 distributed integration groups plus the isolated fault scenarios. The Phase 2 suite confirmed broker redelivery, digest-checked data exchange, manual capability admission, outbox recovery, and S3 corruption and retention handling.

Phase 2 already had an authorization-aware Artifact Store and could resume a waiting DAG after an operator registered a trusted worker. Registry registration lacked provenance and image approval. This increment adds an isolated Factory governance profile and preserves the prior 0.1 and 0.2 wire contracts.

## Architecture

```mermaid
flowchart LR
    User[Workflow client] --> Runtime
    Runtime --> PG[(PostgreSQL)]
    PG --> Factory[Factory and designer]
    Factory --> Source[Immutable source and provenance]
    Source --> Builder
    Builder --> OCI[(Private OCI registry)]
    OCI --> Validator[Independent Validator and Syft]
    Validator --> Policy[Policy and human approval]
    Policy --> Controller[Deployment Controller]
    Controller --> Engine[Trusted local Docker operator]
    Engine --> Worker[Stats worker by immutable image]
    Worker --> Bus[(JetStream)]
    Worker --> S3[Artifact Store and S3]
    Controller --> Registry
    Registry --> Runtime
```

```mermaid
sequenceDiagram
    participant R as UMP Runtime
    participant F as Factory
    participant B as Builder and OCI Registry
    participant V as Validator
    participant P as Policy
    participant D as Controller and Docker operator
    participant S as Statistics worker
    R->>F: Persist waiting capability
    F->>F: Resolve and generate trusted source
    B->>B: Acquire lease and assemble OCI image
    V->>B: Verify the manifest, config, and source layer
    V->>V: Test a separate isolated container and publish SBOM evidence
    P->>P: Record human approval bound to the digest
    D->>B: Promote exact image into approved repository
    D->>S: Load and start the authorized image
    D->>S: Inspect isolation, identity, and transport readiness
    D->>R: Activate the Registry binding
    R->>S: Pin the image and dispatch with an authorized artifact reference
    S->>R: Return verified statistics via Artifact Store and JetStream
    R->>R: Resume the dependent Report Generator task
```

| Component | Files and evidence |
| --- | --- |
| Resolver, designer, generation and request recovery | `services/factory/{app,design,resolver,store}.py`, `templates/factory/`, `src/ump/factory.py` |
| OCI assembly, registry and promotion | `services/factory/{builder,oci}.py`, `infrastructure/docker/phase3/registry.yaml`, pinned Distribution 3.0.0 |
| Conformance and image inventory | `services/factory/{validator,inspection}.py`, pinned Syft 1.44.0 |
| Approval and deployment | `services/factory/{policy,controller,operator}.py`, `examples/factory_operator.sh`, PostgreSQL role grants |
| Runtime and Registry integration | `services/distributed/`, `services/workers/app.py`, `services/factory/workers.py`, phase-specific broker and identity bootstrap |
| Infrastructure and tests | `compose.factory.yaml`, `infrastructure/docker/phase3/`, `tests/factory/`, GitHub Actions |
| Contracts, state machines and operations | `spec/UMP-0.3.md`, `spec/schemas/factory/`, `spec/factory/lifecycle.md`, `docs/factory.md`, `SECURITY.md`, ADR 0005 |

Compose runs the Factory, policy, deployment control, private OCI registry, Normalizer and Report Generator alongside the existing runtime. Builder and Validator use on-demand containers. The operator launches the statistics container from approved bytes. Only repository-owned template slots `stats-v1` and `stats-v2` receive workload identities in this profile.

## Concrete evidence

A local ARM64 demonstration generated a candidate for `factory.statistics`, built and independently validated OCI image `sha256:5e454d6ab44e8fa482293173baad162dba48e25dd3f99b444162116e0802f3bd`, and recorded approval for that digest. Syft reported 3,525 CycloneDX components and 153 components with license annotations for that build. The external conformance check exercised the statistical oracle, invalid contracts, health, resource inspection, and an isolated credential-free network.

Deployment `30721994-6c97-4181-ae22-e978e8aa6027` became `READY`. Workflow `606fa8b0-7c15-4a63-9f19-79d000f9449b` resumed without a Runtime restart. Workflow `075d5d05-eb80-43ad-b65d-c37d45a662d1` reused the same digest. Both reports contained four words, 27 characters and a mean word length of 6.00. The stats worker read Normalizer's authorized S3 object and Report Generator independently read the new worker's result through Artifact Store.

The [operating guide](../factory.md) provides commands for review and approval. The [lifecycle specification](../../spec/factory/lifecycle.md) distinguishes produced events and reserved states.

## Limits and next milestone

- Scope is a deterministic template on the trusted local Docker engine. The inference interface is independent of model providers. Live API/local model adapters, generated-code execution, and isolation using gVisor, Kata, or VMs remain gated. The overall Phase 3 is partial under the requested criterion for real AI generation.
- The builder pins the SDK exported from the trusted Compose factory and records the actual config and manifest digests. The operator's engine inspection is trusted. Remote orchestrators, externally verifiable signing and attestation, encrypted transport, and continuously authenticated runtime evidence remain pending.
- The independent scanner validates the candidate layer and inventories the image. The locked Python dependencies passed `pip-audit 2.10.1` with zero known vulnerabilities. A native CVE database scan, broader secret scanning, automated remediation, and stronger host isolation tests were outside that result.
- Lease expiry and bounded scratch space recover interrupted builds. Retirement removes the scoped container and approved manifest. Candidate source and reports remain available for audit. Registry blob garbage collection and long-term retention automation require an operator procedure.
- Functional tests cover trusted execution and sampled limits. Generation timeout, token metering, and dependency allowlists for external models are tied to the gated provider mode. The current provider accepts a single generation with zero inference tokens and zero model costs.
- Phase 4 should integrate AIProvider, CapabilityPlanner, SemanticCapabilityResolver, MCP and A2A through the declared ports. Treat a model's proposals as untrusted inputs and preserve the authority checks.
