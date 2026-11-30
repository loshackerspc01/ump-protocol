# Roadmap

## 1. Container-Native Foundation

Compose development environment, separate HTTP Registry and Runtime, PostgreSQL persistence, versioned JSON contracts, and containerized tests. The reference supports a trusted synchronous text execution and durable artifact lookup. The original in-process DAG and provisioning fixture remain available for testing. See the [coverage and verification report](docs/architecture/container-native-foundation.md).

## 2. Distributed Communication

Implement the NATS JetStream binding with redelivery, bounded retries, dead-letter handling and consumer deduplication. Add an outbox dispatcher, S3-compatible artifact storage with scoped access, and durable DAG scheduling with parallel tasks and recovery. Demonstrate two independently containerized capabilities exchanging an authorized artifact reference. Evaluate CloudEvents, AsyncAPI, and OpenTelemetry.

## 3. Dynamic Service Factory

Implement a persisted capability lifecycle, typed service templates, reproducible isolated OCI builds, and independent contract and security validation. Add SBOMs, image signing and scanning, policy decisions, approvals, deployment health checks, rollback, quarantine, and revocation. Verify stronger isolation before enabling execution of generated code.

## 4. AI Integration

Integrate provider-independent planning and capability generation. Evaluate MCP and A2A adapters against concrete interoperability requirements. Add a Python SDK and validate the protocol against other languages.

## 5. Production Readiness

Scale the runtime and registry, add workload identities and disaster recovery, and exercise observability, conformance, and cross-language compatibility. Evaluate Kubernetes once the container reference can demonstrate a complete distributed workflow.
