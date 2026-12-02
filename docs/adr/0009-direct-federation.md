# ADR 0009 — Direct federation between independent UMP authorities

Accepted for the 0.7 reference implementation.

Assign each authority its own Runtime, Registry, message bus, database, artifact storage, and operator trust configuration. Establish explicit, non-transitive peer relationships using a verified certificate chain and a pinned leaf. Terminate HTTPS on a dedicated edge and carry the verified leaf only over the edge's private Unix socket.

Keep the root DAG local and submit idempotent child workflows to remote Runtime instances. Scope discovery and transfers to an exact capability version and region and to operator-attested synthetic data. Keep a durable outgoing queue, incoming acceptance record, deduplicated event inbox, and metadata-only lineage. The existing Runtime SDK commits the verified result locally before allowing dependents to run.

This offers bounded recovery under interruption without sharing bus credentials or relying on a global scheduler. Explicit single-target routing avoids duplicate execution in another domain after an ambiguous timeout. Leaf pin changes need coordination. Each domain owns revocation, cancellation and retention of copies. The reference does not provide a production certificate authority or global consistency guarantee.
