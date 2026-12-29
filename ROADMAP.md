# Roadmap

0.1.0-dev — Rust reference runtime: manifest, discovery, DAG, results, trusted fixture handlers, Training Mesh catalog/inference adapters, conformance tests and a local HTTP/1.1 JSON binding. Agentic Mesh and AI Workspace use UMP workflows for Training Mesh inference. JSON values use Serde; protocol contracts remain transport-independent.

0.1 milestone — formal JSON Schemas, version negotiation, error envelopes, conformance fixtures, schema compatibility, stable service selection.

0.2 milestone — HTTP/event transport adapters, persistent registry and artifact store, scoped identities, durable state/outbox, deduplication, parallel scheduling and recovery tests.

0.3 milestone — lifecycle authority, candidate code generation, independent security checks, isolated builds and runtime, approval, health checks, promotion and rollback. No generated service auto-execution before these controls exist.

0.4 milestone — adapters for existing AI/tool protocols, cross-language interoperability and published conformance suite.

First success criterion: two separate service processes exchange a validated output reference via a durable workflow; a missing capability can be provisioned safely and reused in a later run.
