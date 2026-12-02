# UMP 0.8 deployment reference

This document preserves the wire contracts of profiles [0.1](UMP-0.1.md) through [0.7](UMP-0.7.md). It defines the reference deployment's verification scope. Peer and client interoperability follows the capabilities and versions supported by each endpoint.

## Portable behavior

- An authorized workflow submission is bound to its identity and idempotency key. Equivalent repeats resolve to the same workflow. Conflicting content under the same key is rejected according to the active profile.
- Workflow state, pinned service version and accepted terminal outcome survive replacement of an execution process. A worker can retry a timed-out task under a fresh execution identity when policy permits it.
- Artifact references remain bound to their workflow and authorized reader. Consumers verify the checksum, size and schema before using the bytes.
- Each installation owns its state and credentials. Optional federation keeps explicit peer trust and scope enforcement at each authority.
- Capability activation, quarantines and revocations are governed by local authorization and the applicable profile contracts.

These properties apply independently of the orchestrator, database, transport, runtime language and presentation framework. The reference can redeliver work. Services with external side effects need a durable idempotency boundary.

## Compatibility and conformance

| Contract | Versioned source | Positive fixture | Negative fixture |
| --- | --- | --- | --- |
| Local discovery and HTTP execution | [HTTP binding](transport/HTTP-0.1.md) and [schemas](schemas/) | `tests/integration/run.sh` | Invalid manifest and denied artifact reads |
| Asynchronous delivery and artifacts | [0.2](UMP-0.2.md) | Diamond DAG with verified output | Corrupted bytes, unauthorized delivery, conflicting submit and stale attempts |
| Approval and revocation | [0.3](UMP-0.3.md) | Approved template resumes waiting workflow | Unapproved activation and invalid candidates |
| Cognitive and adaptive extensions | [0.4](UMP-0.4.md), [0.5](UMP-0.5.md) | Scoped decision references and verified run evidence | Invalid plans and stale proposals |
| Federated negotiation | [0.7](UMP-0.7.md) | `tests/federation/run.sh three` | Revoked, partitioned and foreign peers |
| Deployment observation | [Kubernetes reference](../docs/production/kubernetes.md) | Authorized Studio inventory | Anonymous and nonoperator requests |

Phase 9 can extract language-neutral positive and negative vectors from these versioned contracts, including expected artifact hashes, capability negotiation and downgrade cases. Run the same fixtures across independent SDKs and implementations. Keep availability and performance evidence attached to a specific implementation and topology.
