# ADR 0003 — Async event standards evaluation

Proposed for Phase 2.

## Context

Phase 1 commits a UMP event envelope. A future JetStream consumer should consume it using documented event and channel conventions.

## Proposal

Evaluate CloudEvents 1.0 as the binding wrapper. Map UMP event ID, source identity, event type, and timestamp to CloudEvents context and carry the UMP execution document as event data. Preserve correlation, causation, and artifact metadata in the UMP document. Define tests for how consumers handle disagreements between wrapper and document. Use AsyncAPI to describe channels, producer and consumer operations, messages, and correlation. Keep delivery, retry, and dead-letter rules explicit in the JetStream binding. [CloudEvents 1.0.2](https://github.com/cloudevents/spec/blob/v1.0.2/cloudevents/spec.md), [AsyncAPI 3.0](https://www.asyncapi.com/docs/reference/specification/v3.0.0).
