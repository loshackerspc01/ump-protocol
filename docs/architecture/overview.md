# UMP reference architecture

The audited tree at `588231e` implements optional profiles on top of the original HTTP Registry and Runtime. The diagrams follow implemented flows from the distributed Compose reference. Kubernetes exercises a subset of these components in a single-node lab.

```mermaid
flowchart LR
    client[Authenticated workflow client] --> runtime[Runtime API]
    studio[Studio gateway] -->|Owner-scoped API calls| runtime
    runtime -->|Resolve and pin version| registry[Registry]
    runtime --> pg[(PostgreSQL state and outbox)]
    pg --> dispatcher[Outbox dispatcher]
    dispatcher --> bus[(NATS JetStream)]
    bus <-->|Commands and results| workers[Isolated workers]
    bus --> orchestrator[Orchestrator]
    orchestrator --> pg
    workers -->|Attempt-scoped grants| artifact[Artifact Store]
    orchestrator -->|Verify result before scheduling dependents| artifact
    artifact --> pg
    artifact --> s3[(Private S3-compatible object storage)]
```

PostgreSQL holds execution state and the transactional outbox. JetStream delivers commands and result references. Artifact Store mediates access to bytes and validates scope and integrity. Runtime applies results idempotently and pins a Registry identity before dispatch. [Distributed workflow and message lifecycle](distributed-communication.md) · [JetStream binding](../../spec/transport/JetStream-0.2.md).

```mermaid
flowchart LR
    client[Authenticated text request] --> cognitive[Cognitive Core]
    model[Optional configured model] -->|Proposed intent| cognitive
    cognitive -->|Validate plan and submit| runtime[Runtime]
    runtime -->|Authorized missing capability| factory[Trusted-template Factory]
    factory -->|Build OCI candidate| oci[(Private OCI registry)]
    oci --> validator[Independent Validator]
    validator --> policy[Policy and human approval]
    policy -->|Decision bound to exact digest| deploy[Deployment Controller and operator]
    deploy -->|Activate approved workload and binding| registry[Registry]
    registry -->|Resolve approved version| runtime
    runtime -->|Verify execution artifacts| cognitive
```

Factory builds repository-owned templates. The validator, approver and deployment authority are separate from model inference. Adaptive consumes Runtime observations for bounded holdout evaluation and requires separate approval for promotion. Studio displays authorized evidence through the gateway. [Cognitive](ai-cognitive-integration.md) · [Factory and workload lifecycle](dynamic-service-factory.md) · [Adaptive](adaptive-runtime.md) · [Studio](studio.md).

```mermaid
sequenceDiagram
    participant O as Origin Runtime
    participant A as Origin federation proxy
    participant B as Authorized peer gateway
    participant R as Peer Runtime and Artifact Store
    O->>A: Grant scoped read of the source artifact
    A->>B: Establish pinned mTLS and request delegation
    B->>R: Start durable workflow on an approved capability
    R-->>B: Return verified artifact metadata and bytes
    B-->>A: Return scoped result with digest and lineage
    A->>O: Verify and write through the local output grant
```

Each peer preserves its own Registry, storage and policy. Direct peer trust and negotiated grants bound the reference federation. The shared evidence covers synthetic workloads and the existing transport bindings. [Federation and trust](distributed-federation.md) · [Conformance scope](../audits/conformance-report.md).

The Kubernetes lab replicates application control-plane processes and JetStream on one node. PostgreSQL and object storage use retained persistent volumes. Recovery verifies restoration into an isolated namespace using new credentials and a new broker. [Kubernetes topology](../production/kubernetes.md) · [Security boundaries](../../SECURITY.md) · [Recovery results](../audits/disaster-recovery-report.md).
