# UMP 0.2 distributed profile

This profile adds durable workflow orchestration to the [0.1 HTTP profile](UMP-0.1.md). Both use JSON Schema Draft 2020-12. Implementations MUST use a local schema catalog and reject documents whose protocol or schema version they do not support. The 0.2 envelope requires protocol version `0.2` and schema version `1`. Media types and transport addresses belong to each binding.

## Schemas

| Contract | Purpose |
| --- | --- |
| [ServiceManifest](schemas/distributed/distributed-manifest.json) | Advertise one immutable service version, its capability, literal input and output schemas, dependency slots, and the handler's declared idempotency |
| [WorkflowDefinition](schemas/distributed/workflow-definition.json) | Submit a finite DAG. Each task can carry literal input, named dependencies, an optional service pin, a deadline budget, and a maximum attempt count |
| [MessageEnvelope](schemas/distributed/message-envelope.json) | Shared message identity, origin, timestamp, and version fields. Validate a concrete schema at delivery |
| [Task command](schemas/distributed/task-command.json) | Request an execution attempt. Includes a service pin, deadline, causal identity, and authorized artifact references |
| [TaskEvent](schemas/distributed/task-event.json) | Report execution progress, completion, failure, timeout, cancellation, retry, or other task events |
| [WorkflowEvent](schemas/distributed/workflow-event.json) | Describe workflow lifecycle transitions |
| [ExecutionRequest](schemas/distributed/direct-execution-request.json) and [ExecutionResponse](schemas/distributed/direct-execution-response.json) | Exchange a bounded synchronous request and response outside a workflow |
| [ArtifactReference](schemas/distributed/artifact-reference.json) and [ArtifactEvent](schemas/distributed/artifact-event.json) | Describe stable object identity, ownership, integrity, and lifecycle |
| [CapabilityRequest](schemas/distributed/capability-request.json) | Request a missing capability or report resolution or expiry |
| [StructuredError](schemas/distributed/structured-error.json) | Convey a bounded error message, code, and retryability |
| [ServiceHealthEvent](schemas/distributed/service-health-event.json) | Describe a service registration or health change |
| [QuarantineEvent](schemas/distributed/quarantine-event.json) | Record invalid material by digest and bounded reason |

The enclosing subject or endpoint determines the concrete contract, including the distinction between a request command and a task event named `task.requested`. Message and attempt identifiers are independent UUIDs. A retry of the same attempt retains its command ID and idempotency key. A new execution attempt receives a new execution ID and key. Messages propagate correlation, causation, and optional W3C trace context. Outcomes MUST match the authenticated service identity, service version, workflow, task, execution, attempt number, and originating command. [W3C Trace Context](https://www.w3.org/TR/trace-context/).

## Execution and consistency

A runtime MUST reject cycles, missing dependency nodes, duplicate task IDs, and mismatched dependency schemas. The reference evaluates equality of installed schema identifiers for dependency compatibility. Once selected, a binding remains pinned through later attempts. The runtime MUST wait for all validated dependencies, then grant the execution access to those references before dispatch. Distributed text excludes U+0000. The reference caps inline task payloads at 32 KiB and transfers larger data through artifact references. Admission MAY accept a missing capability and retain the workflow until an authorized operator registers a matching binding or the deadline expires.

Task state transitions MUST be protected by a transaction, lease, or equivalent authority. A result MUST pass validation and reference verification before dependents can start. The runtime MUST ignore late or duplicate results that no longer apply. Cancellation revokes the active grants and stops scheduling further attempts. A handler already computing MAY finish locally. Its outcome cannot change cancelled state. An implementation MUST document whether a handler can be safely re-executed after uncertain delivery.

Use a transactional outbox or equivalent for changes that need publication. Receivers MUST assume at-least-once delivery. A broker acknowledgement and a durable outcome are separate. Bindings MUST specify limits, authentication, retry policy, and dead-letter behavior.

[JetStream binding](transport/JetStream-0.2.md) · [Artifact access and retention](artifacts/0.2.md) · [Event catalog](events/0.2.md)

The [0.3 Factory profile](UMP-0.3.md) governs managed bindings. Their execution continues to use the 0.2 contracts.
