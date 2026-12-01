# UMP 0.7 Federation profile

Federation is an optional profile for independent UMP authorities. Each instance owns its Registry, workflows, event transport, artifact store, policies and credentials. UMP 0.1–0.6 messages and execution APIs remain valid. The profile defines semantics independently of storage, networking, programming language and AI provider. The reference binding is HTTPS and JSON. Draft 2020-12 schemas live in [the federation catalog](schemas/federation/).

## Identity and direct trust

An instance presents a stable instance ID, a trust domain, environment, region, supported protocol version and features, a rotating identity fingerprint, and an expiration. The instance authenticates the transport before any operational message. The reference binds DNS, an X.509 chain and a leaf fingerprint to a peer on the initiating side. The receiving edge verifies client certificates and maps the verified leaf to an active operator-approved peer. Callers cannot nominate endpoints, install trust, or acquire authorization by declaring an ID.

A peer relation confers only explicitly provisioned imports and exports. It cannot confer rights to other peers. Use a bounded nonce with authenticated initiator, responder, version, declared identity and expiry. A successful response echoes the nonce and presents its bound identity. The reference applies a 30-second inbound handshake lease. Nonces expire. Neither TLS nor a handshake by itself authorizes an execution or a transfer.

## Capability references and policy

The portable capability identity has the form `ump://instance-id/service-namespace/capability-id@service-version`. Discovery returns only authorized, explicitly exported bindings from the serving Registry. The binding associates an implementation ID and version, schemas, region, classification, limits, and expiry. A consumer MUST check its configured audience, exact capability and schema pins, policy, residence constraints and budget before using a discovered record. A cached record confers no grant. The reference resolves one configured direct target per operation and revalidates imports, exports and TTL. A transient disconnect leaves attempts queued until the deadline. This binding has no alternate-route or local fallback.

## Execution and recovery

The initiator sends an execution request with correlation, workflow and task identity, a versioned capability reference, a stable idempotency key, trace context when available, an expiry, a bounded remote execution budget and a separately validated artifact. The remote authority authenticates, checks the scope and persists an immutable acceptance record before scheduling. The reference derives the child workflow ID from the authenticated peer and stable request key. Replays return the existing ID. A conflicting body under the same key is rejected. A timeout is ambiguous and recovery MUST query or replay the same binding before considering task failure.

The origin owns the root DAG, including dependent release and result evaluation. The remote authority owns its child DAG and scheduler. Its status, result and cancellation operations are scoped to the originating peer and expiring request. A completed response is evidence only after the origin verifies the child ID, correlation, contract, artifact provenance and checksum. Cancellation is cooperative and must be reconciled on reconnection. An origin MUST NOT treat a transport failure as evidence of remote rollback. At-least-once delivery and idempotent pure handlers bound effects. The protocol offers no cross-domain global transaction.

## Artifact sovereignty

A transfer describes `ump-artifact://instance-id/artifact-id`, origin, destination, workflow, classification, schema, content type, byte count, digest and bounded inline bytes. The reference serializes UTF-8 JSON with recursively sorted keys, no insignificant whitespace and finite numbers. The sender builds it from an active task grant scoped to an explicit source artifact. The receiver checks scope, size, SHA-256 and local schema before scheduling or accepting bytes. A portable reference contains no credential, URL to follow, or right of access. Result bytes enter the origin Artifact Store through normal task grants and a new local artifact ID. The coordinator retains source and result references with the remote workflow ID and root task.

Version 0.7's reference allowlist admits operator-approved `public-synthetic` sample text only. Owner, route and exact pinned region are additional constraints. No document, conversation, memory, embedding, OCI image or arbitrary URL is implicitly transferable. The operator is responsible for attestation, legal residence and retention policies.

## Authorized events

The reference bridge exposes a bounded per-execution feed to the authenticated peer owner. It projects only transfer verified, execution accepted, completed, failed, and cancelled metadata from the remote audit table. The consumer verifies origin, destination, correlation, allowed type, expiry and increasing sequence, and transactionally persists a deduplicated inbox and checkpoint. No bridged event is automatically re-forwarded. Workflow state transition remains gated by authenticated status and artifact verification. Studio uses an independent authorized SSE projection for local peer and catalog changes and owner-scoped Runtime signals for task updates.

## HTTP reference binding

| Operation | Path under `/federation/v1` |
| --- | --- |
| Negotiate | `POST /hello` |
| Discover authorized bindings | `GET /catalog` |
| Accept a delegated execution | `POST /executions` |
| Inspect or reconcile | `GET /executions/{id}` |
| Retrieve authorized transfer | `GET /executions/{id}/result` |
| Cancel | `POST /executions/{id}/cancel` |
| Resume bounded execution evidence | `GET /executions/{id}/events/{after}` |

Transport-independent schema and storage boundaries allow other bindings. Implementations need test vectors for canonical JSON and authenticated identities before claiming interoperability across languages or providers.
