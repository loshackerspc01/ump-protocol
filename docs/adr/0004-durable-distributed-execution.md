# ADR 0004 — Durable distributed execution

Accepted for the Phase 2 reference.

## Context

The 0.1 profile offered a synchronous handler and a PostgreSQL event journal. An asynchronous workflow needs stable service pins, independently recoverable message delivery, and a way to prove that a result belongs to the currently authorized attempt.

## Decision

Introduce an additive 0.2 profile. Keep the released 0.1 schemas and endpoints available. The planner commits each attempt, scoped artifact grant, and pending command in one PostgreSQL transaction. A dispatcher confirms JetStream persistence before marking its outbox row sent. A distinct inbox transaction deduplicates worker outcomes and updates the workflow. A transaction-level scheduler lock enforces the global attempt limit. Per-workflow row locks serialize timeout, cancellation, and result processing.

Use authenticated JetStream subjects and independent HTTP artifact credentials. A separate store manages S3 reservations and scoped references. PostgreSQL retains the workflow and audit state and Garage retains the payload bytes. The reference uses pure handlers because a side-effecting capability needs a separate idempotency or compensation policy before retries can be safe.

CloudEvents would make interoperability with existing envelopes easier, at the cost of maintaining mapping and consistency checks during the first distributed iteration. This reference uses native UMP messages. The binding records a future translation and distinguishes defined events from actual producers. [JetStream delivery semantics](https://docs.nats.io/concepts/jetstream), [CloudEvents specification](https://github.com/cloudevents/spec/blob/v1.0.2/cloudevents/spec.md).
