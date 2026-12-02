# UMP 0.1 — working draft

UMP defines contracts for advertising capabilities and exchanging execution outcomes. This experimental draft uses MUST and SHOULD to express requirements for implementations of the corresponding profile. Bindings specify how messages move across a transport. Use the [roadmap](../ROADMAP.md) for implementation status.

## Contracts

Implementations MUST validate wire documents with the bundled [JSON Schema Draft 2020-12 schemas](schemas/) and enable validation for the declared UUID, URI, and date-time formats. Schema IDs are stable identifiers for resolution from a supplied schema catalog. Implementations MUST resolve the bundled schema references locally and MUST authorize any use of additional schemas.

| Document | Requirements |
| --- | --- |
| [Manifest](schemas/manifest.json) | An immutable pair of service ID and service version, one advertised capability, input and output schema URIs, and requested permissions |
| [Execution request](schemas/execution-request.json) | A request envelope, capability, and object payload. An explicit pin includes both target service and service version |
| [Execution response](schemas/execution-response.json) | The chosen service and version, execution ID, original request ID as causation ID, and terminal status |
| [Terminal event](schemas/event.json) | The execution outcome with an independent message ID and event ID. Completion requires a successful status and failure requires a failed status |

Envelopes require protocol version `0.1`, schema version `1`, a message type, message ID, UTC timestamp, correlation ID and source service. UUIDs use lowercase hyphenated text. Identifiers use up to 128 lowercase ASCII characters. Service versions have three numeric components of up to nine digits each. Timestamps use RFC 3339 with an uppercase `Z` suffix. The request payload contains at most 64 top-level properties, with its remaining constraints defined by the resolved input schema.

The optional workflow ID and task ID MUST appear together. A receiver emitting an outcome MUST preserve the request's correlation ID and any workflow, task and trace fields. Trace context carries a version 00 traceparent and an optional opaque tracestate string. [W3C Trace Context](https://www.w3.org/TR/trace-context/). The HTTP reference caps inbound documents at 65,536 bytes. Other bindings MUST specify their maximum message size.

A success carries an artifact reference with an ID, media type, schema URI, SHA-256 digest, owner, permissions and retention policy. This profile supports one JSON artifact per success. A failure carries an error code, display message and retryable flag. The schemas reject unrecognized envelope fields. Wire consumers MUST reject unsupported protocol and schema versions. Any future negotiation or compatible extension must be explicitly defined by the binding. Service version selection is independent of the wire version.

## Discovery and execution

A registry MUST preserve the content of an existing service identity. An identical registration MAY be treated as a replay. A change requires a new version. A registry MUST document its deterministic selection rules and honor an explicit version pin when supported. A registered manifest describes a capability. The execution authority MUST independently verify identity, permission and an executable binding.

Before executing, the receiver MUST resolve and pin the manifest, validate its inputs, and enforce execution limits. Before publishing completion or releasing dependent tasks, it MUST validate the result and durably commit it together with the corresponding execution state. A transport that publishes outside that transaction MUST use a transactional outbox or equivalent consistency mechanism. Downstream tasks receive authorized artifact references and verify integrity using the bytes returned by the artifact store.

A workflow is a directed acyclic graph. The runtime MUST validate its topology before dispatch. Tasks may reference only outputs of declared dependencies. Bindings MUST document timeouts, retry limits, acknowledgement semantics, duplicate detection and concurrency control. Async consumers MUST tolerate at-least-once delivery and define dead-letter handling. A stable request identifier correlates retries. Any stronger execution guarantee requires evidence across the specific binding and its side effects.

## Lifecycle and security

Discover compatible services and consider composing them before requesting a new capability. An independent lifecycle authority MUST validate provenance, dependencies, security policy and conformance, require approval where applicable, isolate builds and run health checks before registering a generated service. Generated code MUST receive authorization from an independent authority. Deployment and revocation operations MUST be scoped and auditable. Service output MUST be treated as untrusted data.

A distributed binding MUST define service authentication, minimum permissions, artifact authorization and revocation. A development binding MAY constrain testing to a documented trusted network. Use [the HTTP development binding](transport/HTTP-0.1.md) for Phase 1. The [0.2 distributed profile](UMP-0.2.md) adds durable workflow orchestration and a JetStream binding.

The optional [0.7 Federation profile](UMP-0.7.md) composes independently authorized instances using separately versioned contracts. It preserves existing service and execution bindings.
