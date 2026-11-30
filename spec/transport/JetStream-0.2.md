# UMP 0.2 NATS JetStream development binding

The Compose reference uses a file-backed stream named `UMP` on one NATS node. Messages are UTF-8 JSON of at most 65,536 bytes, with a 96 MiB stream budget and two-day retention. The stream rejects new messages when full so the dispatcher can retain pending messages in PostgreSQL. Duplicate IDs are suppressed by JetStream for 120 seconds. Runtime also keeps a persistent inbox, covering duplicate event IDs outside that window.

| Subject | Publisher | Durable consumer |
| --- | --- | --- |
| `ump.command.<service>.<version>` | Dispatcher only | The named worker and its exact version. Dots in a version become underscores |
| `ump.result.<service>` | Service named by the subject | Runtime |
| `ump.health.<service>` | Service named by the subject | Retained for operators |
| `ump.event.<type>` | Dispatcher publishes validated outbox rows | Retained for operators and future consumers |
| `ump.dead.<type>` | Dispatcher publishes task exhaustion and quarantined result digests | Retained for operators |
| `ump.dead.worker.<service>` | Named worker publishes a rejected command digest | Retained for operators |

The bootstrap identity creates the stream and filtered pull consumers. Workload principals have distinct passwords, private reply inboxes, and subject-level publish rights. The result subject supplies an authenticated service identity that Runtime checks against the envelope and pinned binding. Workers can publish results only for themselves and pull only their own commands. The local single-node reference uses isolated, unexposed networks and plaintext transport.

Durables use explicit acknowledgements, an acknowledgement wait of 75 seconds, a delivery limit of 12, and at most eight outstanding acknowledgements. Connections reconnect after temporary broker outages. Intent to publish is committed alongside workflow state and retried with backoff and jitter until the broker acknowledges it. A dispatcher crash in the window between broker acknowledgement and database commit can cause another publication. Runtime commits the inbox entry and state together before acknowledging accepted events. Malformed results are terminated after a durable quarantine entry. Malformed commands are terminated after a diagnostic publication. Repeated application failures produce a dead-letter event and terminal task state. JetStream's own maximum delivery advisory remains available to operators. The reference has no automatic archival or replay of advisory exhaustions.

Each attempt has a persisted deadline and an independent execution ID. Attempts that expire are reconciled after restart. The reference retries only pure handlers. Old commands run through the grant check before handler execution, and late outcomes cannot overwrite the active attempt. See [NATS pull consumers](https://docs.nats.io/learn/jetstream/pull-consumers) and [NATS authorization](https://docs.nats.io/learn/security/authorization).

CloudEvents was evaluated for interoperability. Phase 2 uses the native UMP envelope and subject rules. A future CloudEvents mapping would copy the message ID, authenticated source, message type, and timestamp into `id`, `source`, `type`, and `time` and preserve the validated UMP document as `data`. This binding does not advertise CloudEvents conformance. [CloudEvents specification](https://github.com/cloudevents/spec/blob/v1.0.2/cloudevents/spec.md).
