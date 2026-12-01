# ADR 0008 — Studio as a scoped UMP client

Accepted for the optional development profile.

## Context

A visual workspace needs service inventory, versioned graphs, workflow progress, and enough Factory evidence to review an exact build. The execution and approval authorities already exist.

## Decision

Use a static React and TypeScript frontend and a separate FastAPI backend for the browser. The gateway authenticates owner-scoped sessions and delegates work to the existing APIs. Its PostgreSQL role reads narrow projections of Registry bindings, Runtime workflows and events, Artifact Store references, and Factory metadata. It writes only Studio sessions, drafts, submission identities, and Studio audit entries.

Replay a bounded portion of the durable outbox through owner-scoped SSE. Carry correlation IDs and deduplicate by message ID. Keep canvas layout separate from the workflow document. Preserve a draft revision before submitting to Runtime and retain a stable execution identity when a submission is replayed.

An approval requires an approver session and a separate operator credential used for one Factory Policy request. The gateway checks the matching candidate digest and forwards the decision. Factory Policy independently validates and records it. The deployment service and its operator retain activation authority.

## Consequences

Runtime and Factory can continue while Studio is offline. Development credentials are filesystem-backed and localhost HTTP is supported. Operational TLS termination, federated identity and deployment-wide audit are distinct integration steps.
