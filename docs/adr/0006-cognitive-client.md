# ADR 0006 — Durable cognitive client with independent policy

Accepted for the local development reference.

## Context

Text intent is probabilistic with a real model. Authorization, task dependencies, contract compatibility, completion and evidence require deterministic decisions and persistent state.

## Decision

Run a separate authenticated consumer of Registry, Runtime, Artifact Store and Factory. Use a small bounded classifier for model inference. Implement two document-analysis profiles using exact capability contracts. Validate every proposed workflow against approved topology, contract, budget and permission policy. Keep durable leases, revisions, evaluation summaries and owner-visible audit events in a separate PostgreSQL schema. Reconcile Factory through its owner-scoped API and the existing Runtime waiting mechanism. Keep human approval in the existing operator path.

Use local retrieval with explicit consent and deterministic feature vectors. Use independently computed arithmetic and provenance to evaluate outputs. Promote procedures only after the complete plan passes evaluation and the owner opts in. Store procedure identities and binding signatures with no source text.

## Consequences

A new model adapter can be adopted independently of UMP. Approved planning is limited to the documented capabilities. The current evaluator measures workflow evidence and fixed text-analysis semantics. Production deployment requires a reviewed identity, encrypted transport, storage isolation and orchestration model. Arbitrary code and self-modification remain outside the profile.
