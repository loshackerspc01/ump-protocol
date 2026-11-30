# ADR 0002 — Atomic execution results and terminal events

Accepted for Phase 1.

## Context

The prototype could emit an in-memory completion and lose both the event and the artifact on process exit. A consumer retry could repeat work while another request was completing.

## Decision

Give Registry and Runtime separate PostgreSQL schemas and minimum grants on their respective tables. Registry enforces immutable service versions with a composite primary key. Runtime claims a request through its unique message ID. A single transaction stores the response, terminal event, and exact artifact bytes. PostgreSQL serializes competing claims. A replay that matches the original document returns the same persisted envelope. A conflicting document yields an HTTP conflict. A rollback releases the claim for a later retry.

Use the Runtime table as the Phase 1 event journal. A future dispatcher and outbox delivery state can publish committed events with retry and deduplication. Define interfaces for future event transport, object storage and deployment. The database remains the authority for execution state.

## Consequences

The first binding offers durable synchronous outcomes for the local side-effect-free handler. Moving results to object storage will require an independently verified write before the database commits a reference and a plan for cleaning up orphaned blobs. Remote side effects and at-least-once event delivery require their own deduplication and recovery rules. [Psycopg transaction management](https://www.psycopg.org/psycopg3/docs/basic/transactions.html).
