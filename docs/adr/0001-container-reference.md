# ADR 0001 — Container-native reference and independent services

Accepted for Phase 1.

## Context

The original Python example bundled registration, orchestration, and artifacts in one process. Python type objects described contracts, and CI invoked Python directly on the runner. The first distributed profile needs separately addressable services, durable state, and a uniform development and CI environment.

## Decision

Keep the original `ump.Runtime` and trusted fixture as an in-process example. Use separate FastAPI processes and OCI containers for the network-facing Registry and Runtime. Registry owns manifest registration and discovery. Runtime owns execution state and queries Registry over HTTP to pin a capability. Runtime evaluates only the exact manifest of its bounded, trusted normalizer. Registry accepts other manifests as discovery metadata.

Compose starts PostgreSQL and the application containers in dependency order. Segment the database connections and use separate restricted roles. Use internal networks for the reference. Pin the base images by OCI digest and Python wheels by version and hash. Run the same integration suite in Compose locally and in GitHub Actions.

Keep JSON Schema Draft 2020-12 contracts and the transport binding in `spec/`. Keep deployment details outside the normative core. The HTTP binding supports synchronous discovery and execution. Future adapters can preserve the contracts when replacing the orchestration platform.

## Consequences

The reference can demonstrate finding a capability, executing it and recovering its result after container replacement. Durable DAG orchestration and remote capability execution belong to Phase 2. PostgreSQL and a trusted Compose project are required for this development binding. [JSON Schema Draft 2020-12](https://json-schema.org/draft/2020-12), [Compose startup order](https://docs.docker.com/compose/how-tos/startup-order/).
