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
6. Every binding that crosses a network MUST be encrypted and authenticated in both directions.

## Transport security (HTTP binding)

- The HTTP binding runs over TLS 1.3 only (RFC 8446), following NIST SP 800-52 Rev. 2 and the Mozilla "modern" profile: AEAD cipher suites, ephemeral key exchange, no renegotiation, no compression, no 0-RTT.
- The core requires mutual TLS. A caller MUST present an X.509 certificate issued by the deployment's private CA (ECDSA P-256, extended key usage clientAuth); connections without one, with one from another CA, or in plain text are refused during the handshake.
- The subject common name of the client certificate is the caller's service identity. Where the core records who did something (process events), it uses that identity and ignores self-declared names.
- When the core calls a delegate service it verifies the delegate's server certificate against the same CA and presents its own certificate. Delegates additionally authenticate the core with a bearer token (RFC 6750), which is only ever sent inside TLS.
- Certificates live outside images and repositories, mounted read-only at run time, and are valid for at most 397 days.

## Process events

`POST /v1/events` publishes or updates the state of a long-running process, identified by (service, id): `{"id", "title", "detail", "state": queued|running|succeeded|failed|cancelled, "progress": 0-100|null, "audience": {"users": [...], "owner": bool, "all": bool}, "link"}`. Bodies are limited to 16 KiB; links must be https (or plain http to the local host); text is trimmed and stripped of control characters. `GET /v1/events?user=<id>&owner=<0|1>&limit=<1..20>` returns `{"active": n, "events": [...]}` with the events visible to that user, active ones first, then those finished in the last 15 minutes. The reference runtime keeps at most 500 events in memory and forgets finished ones after 24 hours: it is a live view for notification bars, not an audit trail.

## Reference implementation coverage

The Rust reference runtime provides local manifest validation, unique capability registration, deterministic DAG ordering, cycle/missing reference rejection, typed input/output checks, trusted handler registration, artifact references and completion events. Its HTTP/1.1 JSON binding exposes trusted reference capabilities and adapters for the Training Mesh model catalog and chat completions. Agentic Mesh and AI Workspace can invoke these adapters with the UMP workflow contract. `ai.models.list` and `ai.chat.completions` are provider-neutral adapters for local and cloud models; the caller supplies cloud credentials per request and they are never part of a result artifact or event. `ai.models.list` returns the model ids in `models` and, for `trainingmesh` only, their published properties in `details`, which is an empty array for every other provider. An optional `thinking_level` string is passed to Ollama as `think`; when it is absent, thinking is disabled. Catalog requests to providers time out after 10 seconds. The Training Mesh adapter forwards to the existing Training Mesh OpenAI-compatible inference API; it does not move model weights or training state into UMP. Transport identity is enforced with mutual TLS when certificates are configured; without them the runtime speaks plain HTTP for tests and the demo. The runtime does not provide parallel execution, persistent state, real code generation, fine-grained authorization, or a sandbox. Provisioning callbacks and handlers are trusted developer code only.

The optional ToolAgent adapter forwards `toolagent.*` and `tool.*` as one-task workflows to a separately authenticated service, which owns tool creation, isolation and permissions. UMP never runs that code. `tool.*` manifests are resolved when requested, because the library can grow while the runtime is up; manifests outside those two prefixes are ignored. The optional Security Agent adapter forwards `security.*` the same way to a separately authenticated infrastructure-security service, and the optional Agent Flow Map adapter forwards `flowmap.*` to a separately authenticated service that designs and runs agent workflows in its own sandbox. The gateway itself still has no authentication, so any service on its private network can use these capabilities.

The optional Fermion adapter publishes `fermion/neutrino-2` only while its configured local runtime reports `neutrino-2` in `/v1/models`. `ai.chat.completions` forwards that canonical ID to the runtime as `neutrino-2` using an operator-provided internal key. Documents remain in the caller's RAG pipeline; this adapter does not fine-tune Neutrino weights.

The optional llama.cpp adapter publishes `llamacpp/<alias>` for each model its configured local runtime reports in `/v1/models`, only while that runtime answers. `ai.chat.completions` forwards the alias to the runtime's OpenAI-compatible chat endpoint. Thinking is disabled unless the request sets `thinking_level`. The adapter needs no key and must only be reachable inside the private inference network.
