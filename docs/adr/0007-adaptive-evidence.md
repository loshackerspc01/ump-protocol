# ADR 0007 — Separate adaptive proposals, validation, and promotion

Accepted for the optional 0.5 development profile.

Runtime already persists task outcomes and controls artifact commits. To avoid competing execution state, derive telemetry through a redacted PostgreSQL projection. A JetStream wake-up accelerates reconciliation. Replay and arrival order never determine state. Query the Phase 4 episodic projection at read time so consent and deletion stay authoritative.

Store the reference proposal and candidate before experimentation. Evaluate a held-out synthetic dataset and require actual Runtime timing and checksum-verified results. Use separate database roles and containers for proposal/orchestration, validation, and operator authorization. Only the operator service changes the owner-scoped activation pointer. Its decision covers the exact report digest and environment.

A circuit breaker suspends new candidate submissions after a verified failed active run. Rollback restores the fixed baseline for future work. The prior revision, completed artifacts, and audit history remain available under their existing policies. Independently observed resource accounting and broader equivalence methods are needed for general production use.
