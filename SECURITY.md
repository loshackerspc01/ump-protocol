# Security model

The Factory reference deploys repository-owned deterministic templates on a trusted development engine. Approved slots carry only their own NATS and artifact credentials. Workloads cannot publish another service's outcome, self-register, write approvals, or access a Docker socket. Keep the Compose networks private and the operator tools available only to the engine administrator.

The separate Factory roles write requests, builds, validation, approvals, and deployments. The user must approve an exact OCI manifest digest and its independent evidence. Authorization covers the source and specification hashes, base identity, config and validation digests, permitted environment, and expiry. An HMAC is a local attestation backed by a dedicated key volume. Reviewers can independently inspect the durable decision and OCI image. The operator adapter is part of the trusted computing base and supplies engine inspection evidence.

Trusted candidates run as UID and GID 999, with a read-only root filesystem, a bounded temporary filesystem, no host namespaces or capabilities, resource caps, and private networks. Validator reconstructs the exact OCI digest independently from the pinned SDK and the trusted recipe before import or execution. The independent conformance container receives no workload credentials and runs on a separate validation network. The builder assembles OCI bytes and never executes a candidate or a submitted Dockerfile.

| Risk | Scope |
| --- | --- |
| LOW | Deterministic, isolated operation with bounded workflow artifacts and no external access or sensitive data |
| MEDIUM | Scoped access to additional information or dependencies |
| HIGH | Sensitive data, external connectivity, or persistent side effects |
| RESTRICTED | Host administration, privileged execution, critical credentials, or policy modification |

This reference admits LOW requests with the fixed approved artifact and resource profile. Other risk categories require a distinct reviewed policy and runtime.

Treat Docker restrictions as defense in depth. Before enabling a real generation provider, require a dedicated stronger execution boundary such as audited gVisor, Kata Containers, or a VM. Require authenticated encrypted transport, verifiable image signatures, independently versioned vulnerability data and policy, and runtime audit before admitting untrusted code. The development profile keeps that mode disabled.

Evaluate gVisor for its userspace application kernel and verify syscall compatibility with the chosen SDK. Evaluate Kata or a dedicated microVM runtime when hardware-backed isolation and a separate guest kernel are required. Both need verification on the target host and an independent engine authority. A production policy can consume digest-bound Cosign attestations and independently versioned Trivy vulnerability evidence. [gVisor](https://gvisor.dev/docs/), [Kata Containers](https://katacontainers.io/), [Cosign verification](https://docs.sigstore.dev/cosign/verifying/verify/), [Trivy SBOM scanning](https://trivy.dev/docs/latest/target/sbom/).

## Cognitive profile

The gateway issues separately scoped fixture credentials for two owners. The core uses dedicated downstream credentials and a database role for its own schema. It has no Docker socket, Factory approval key or Registry registration credentials. A bounded PostgreSQL relay emits cognitive audit metadata. Incoming HTTP or model output cannot assert execution or approval state.

Model input is limited to the text request. Retrieved documents, artifacts, memory and model outputs are treated as data. Independent code validates capability bindings, dataflow, permissions, budgets and results. Provisioning uses only the Phase 3 repository-owned statistics template. The optional local model uses an internal network. The optional external adapter alone has direct egress and accepts only calls for explicitly public request text. Keep external overlays disabled unless their data handling and egress are configured.

This is a development profile with shared PostgreSQL and internal bearer-token HTTP. Its guarantees rely on trusted operators, Runtime, Registry and the artifact service. Use encrypted transport, workload identity, reviewed tenant isolation, storage encryption and audited retention controls for production. Refer to the [cognitive architecture and threat model](docs/architecture/ai-cognitive-integration.md).

## Adaptive profile

The adaptive gateway, validator and policy controller have separate PostgreSQL roles. The validator reads synthetic artifacts with a dedicated credential unavailable to Runtime. The policy endpoint and operator credential reside on a separate management network. None of the three services mounts the Docker socket, Factory credentials or Registry registration authority.

The adaptive coordinator treats broker wake-ups as hints and reconciles committed Runtime records. The promotion decision binds the exact candidate and independent evaluation; a failed result can suspend selection until an operator rolls back. Private episodes stay under the existing Cognitive store and its consent lifecycle. The optional OTLP pipeline exports synthetic identifiers and timings locally. See the [adaptive threat model](docs/architecture/adaptive-runtime.md).

## Studio profile

The browser connects to a same-origin gateway. Developer, viewer and approver fixtures use distinct Studio identities. Mutations require a matching origin and session-bound CSRF proof. Factory approval requires a separate independently checked operator credential for the exact validated image digest. The gateway role writes only Studio metadata. It mounts neither the Docker socket nor Factory signing or deployment authority. Owner-scoped snapshots and SSE exclude raw workflow input and credentials. The demo uses fixture-only actions with zero operational delegation.

The development listener is loopback HTTP. Deployments outside that setting require reviewed TLS termination, identity federation, external audit, retention and tenant isolation. The [Studio threat model](docs/architecture/studio.md) records verified controls and pending work.

Report security issues through the [repository Security area](https://github.com/loshackerspc01/ump-protocol/security). Keep credentials and deployment details out of public reports.

## Distributed Federation

The optional 0.7 profile is explicit and non-transitive. Separate TLS leaf pins are bound to a configured peer ID, trust domain and region. Nginx verifies client certificates before proxying over a private per-instance socket. The local control plane authenticates distinct read, proxy and operator credentials. Protect the configured DNS, signing keys, database and container host as independent trust boundaries.

The reference transfers only attested public synthetic artifacts within exact grants. An approved operator may revoke peer pins; credential expiration and revocation are enforced at request time. The gateway retains metadata after stripping temporary body bytes. Each authority owns retention of its durable local artifacts. See the [threat model and validation scope](docs/architecture/distributed-federation.md).

## Kubernetes reference lab

The Helm chart is scoped to an isolated lab. Admission requires an operator-allowlisted digest and Restricted Pod Security. Network policy starts with default deny. Service identities use scoped credential files. Studio's inventory adapter can list Deployments in its release namespace. Keep policy parameters and Pod deployment permissions with the deployment authority. The [threat model and runbooks](docs/production/operations.md) track gates for registry signatures, untrusted code, external secret management and production use.

## Release review

The release decision requires vulnerability and dependency evidence for exact image digests and architectures. Critical findings block approval. A high-severity exception requires a documented owner decision tied to the affected digest and review date. [Security audit](docs/audits/security-audit.md) · [Release gate](docs/audits/release-readiness.md).

The local profile planner binds administration to the checkout and local Docker engine. The cleanup command lists resources by ownership labels. Use the [maintenance guide](docs/operations/maintenance.md) before data-affecting work.
