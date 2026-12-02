# Roadmap

## 1. Container-Native Foundation

Compose development environment, separate HTTP Registry and Runtime, PostgreSQL persistence, versioned JSON contracts, and containerized tests. The reference supports a trusted synchronous text execution and durable artifact lookup. The original in-process DAG and provisioning fixture remain available for testing. See the [coverage and verification report](docs/architecture/container-native-foundation.md).

## 2. Distributed Communication

The 0.2 reference runs a durable DAG on NATS JetStream with a transactional outbox, persistent inbox, version pins, cancellation and deadlines. It exchanges authorized S3 artifact references among four isolated sample workers. The [delivery report](docs/architecture/distributed-communication.md) records implemented coverage and constraints.

## 3. Dynamic Service Factory

The trusted Factory profile provisions deterministic source, publishes an OCI image, runs independent conformance and SBOM inventory, and requires a human approval for activation. It resumes existing 0.2 workflows and supports versioned reuse, rollback and revocation. Real AI generation remains gated by a separate isolation and authorization milestone. See the [Factory report](docs/architecture/dynamic-service-factory.md).

## 4. AI Integration

The 0.4 reference provides a Python AI SDK, a bounded cognitive coordinator, local knowledge retrieval, artifact-based evaluation and approved Factory reuse. See the [verification report](docs/architecture/ai-cognitive-integration.md) and [provider guide](docs/cognitive.md). Cross-language conformance, external agent discovery and arbitrary generated services require separate milestones.

## 5. Adaptive Runtime and operational learning

The optional 0.5 profile compares versioned workflows with authoritative Runtime observations, holdout experiments, independent validation, and audited manual promotion and rollback. See the [Adaptive Runtime report](docs/architecture/adaptive-runtime.md). Automated policy-gated promotion, general workflow transformations, measured infrastructure costs and stronger production isolation are future work.

## 6. UMP Studio

The optional 0.6 reference brings Registry and owner-scoped topology, workflow, artifact, Factory, cognitive and adaptive evidence into a containerized workspace. Design verification uses the three reference frames. [Studio delivery report](docs/architecture/studio.md).

## 7. Distributed Federation

The optional 0.7 reference adds explicit peer identity, mTLS, scoped catalogs, durable delegated execution and artifact verification. Studio shows observed topology and owner-scoped execution lineage. See the [Federation delivery report](docs/architecture/distributed-federation.md) for verified boundaries and outstanding scenarios.

## 8. Production Infrastructure

The optional Helm lab provides replicated UMP processes, a three-replica JetStream stream, retained PostgreSQL and artifact volumes, restricted admission and a live Studio deployment inventory. See the [verification matrix](docs/production/verification.md) for the gates on signed promotion, HA data, autoscaling, GitOps, physical failure domains and measured cost.

## 9. Protocol conformance and multi-language SDK

Extract neutral versioned fixtures, positive and negative cases, transport bindings and version negotiation from the current contracts. Validate independent implementations against the [compatibility matrix](spec/UMP-0.8.md).

## 9.5. Repository cleanup

The release branch consolidates the cleanup inventory, local profile handling, scoped resource review and clean-install verification. Track remaining production gates for storage, infrastructure and conformance in the [cleanup report](docs/audits/final-cleanup-report.md).

## 10. UMP 1.0 release review

Resolve the release gate findings, verify interoperable profiles and approve the exact artifact manifest before publication. [Audit](docs/audits/final-audit.md) · [Release requirements](docs/audits/release-readiness.md).

## Proposals after UMP 1.0

Evaluate additional SDKs and transport bindings through independent implementations and shared contract tests. Explore federated catalog discovery with local installation policy, larger federations, and bridges to open ecosystem standards. Assess specialized local models, inference performance, and stronger sandbox and workload identity controls with separate measurement and safety reviews. These topics are proposals. Approval follows the [UEP process](proposals/README.md).
