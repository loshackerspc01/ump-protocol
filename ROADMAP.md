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

Validate federation across separately administered hosts. Verify availability, secret rotation, restore and retention on real deployments, then define capacity, service objectives and operational recovery. Maintain Compose as the development reference while evaluating optional Kubernetes, GitOps, and alternative transport or identity adapters.
