# UMP 0.1 — working draft

Status: experimental proposal, not a formal standard. Normative requirements below are targets; consult implementation coverage.

## Scope

UMP defines capability manifests, execution requests, result events, and lifecycle coordination. It is not a new network transport. Future bindings should reuse existing standards (e.g. CloudEvents, JSON Schema, AsyncAPI and HTTP/gRPC) where useful; compliance with those standards is not claimed yet.

## Core entities

- Service manifest: immutable service ID and version, capability ID, input/output field types, declared permissions. Future: schema URI/digest, endpoint, provenance, authentication, resource limits.
- Workflow: a directed acyclic graph of tasks, each requesting a capability and optionally referencing named output fields of completed dependencies.
- Execution: resolve and pin a manifest, validate inputs, invoke via an authorized adapter, validate outputs, persist results, then emit completion.
- Result event: event_id, event_type, protocol_version, workflow_id, task_id, service_id, service_version, artifact_id. In this prototype the artifact is an in-memory JSON object. Failure events, trace metadata and durable delivery are future work.

## Lifecycle and security targets

1. Discover a compatible version; try composition before provisioning a new capability.
2. If unavailable, request provisioning from a separate lifecycle authority. A generated candidate MUST NOT gain execution rights merely by declaring a manifest.
3. Production provisioning MUST independently validate schema compatibility, code provenance, dependencies, security policies and conformance tests; enforce approval where required; deploy in isolation, health-check, then register.
4. Execution MUST enforce identity, scoped permissions and limits independently of the model and service. Untrusted output MUST NOT be interpreted as privileged instructions.
5. Production results MUST be durably committed before dependent tasks are dispatched. Distributed bindings MUST specify replay, deduplication, retries and idempotency for side effects.

## Reference implementation coverage

The Rust reference runtime provides local manifest validation, unique capability registration, deterministic DAG ordering, cycle/missing reference rejection, typed input/output checks, trusted handler registration, artifact references and completion events. Its HTTP/1.1 JSON binding exposes trusted reference capabilities and adapters for the Training Mesh model catalog and chat completions. Agentic Mesh and AI Workspace can invoke these adapters with the UMP workflow contract. The adapter forwards to the existing Training Mesh OpenAI-compatible inference API; it does not move model weights or training state into UMP. The runtime does not provide parallel execution, persistent state, real code generation, authentication, authorization, or a sandbox. Provisioning callbacks and handlers are trusted developer code only.
