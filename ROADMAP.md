# Roadmap

## 1. Container-Native Foundation

Compose development environment, separate HTTP Registry and Runtime, PostgreSQL persistence, versioned JSON contracts, and containerized tests. The reference supports a trusted synchronous text execution and durable artifact lookup. The original in-process DAG and provisioning fixture remain available for testing. See the [coverage and verification report](docs/architecture/container-native-foundation.md).

## 2. Distributed Communication

The 0.2 reference runs a durable DAG on NATS JetStream with a transactional outbox, persistent inbox, version pins, cancellation and deadlines. It exchanges authorized S3 artifact references among four isolated sample workers. The [delivery report](docs/architecture/distributed-communication.md) records implemented coverage and constraints.

## 3. Dynamic Service Factory

The trusted Factory profile provisions deterministic source, publishes an OCI image, runs independent conformance and SBOM inventory, and requires a human approval for activation. It resumes existing 0.2 workflows and supports versioned reuse, rollback and revocation. Real AI generation remains gated by a separate isolation and authorization milestone. See the [Factory report](docs/architecture/dynamic-service-factory.md).

## 4. AI Integration

Integrate provider-independent planning and capability generation. Evaluate MCP and A2A adapters against concrete interoperability requirements. Add a Python SDK and validate the protocol against other languages.

## 5. Production Readiness

Scale the runtime and registry, add workload identities and disaster recovery, and exercise observability, conformance, and cross-language compatibility. Evaluate Kubernetes once the container reference can demonstrate a complete distributed workflow.
