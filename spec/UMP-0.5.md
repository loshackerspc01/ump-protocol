# UMP Adaptive Runtime Profile 0.5

Status: experimental extension to [UMP 0.2](UMP-0.2.md) and [UMP 0.4](UMP-0.4.md). Registry remains authoritative for registered bindings, Runtime for workflow executions, Artifact Store for access and integrity, and Factory for provisioning. Adaptive clients use these authorities through existing interfaces.

## Evidence

A workflow observation MUST identify its authoritative execution and cohort. An implementation MUST identify whether a metric was measured, estimated or unavailable. A worker's self-reported clock, cost, quality or resource use MUST NOT establish promotion eligibility. Timing used for ranking SHOULD be derived from an independently controlled receipt or completion record. Cohort comparisons MUST account for relevant workflow, service, input and environment differences.

Raw workflow inputs MUST be kept out of adaptive evidence when identifiers and provenance suffice. Owners MUST control access to retained records. An episode from Cognitive Core MUST preserve its consent and expiration policy. Withdrawal and deletion MUST take effect in adaptive views.

## Proposal, experiment and promotion

An optimization MUST produce an immutable candidate while preserving the source revision, binding identities, objectives and policy. Compatibility and functional equivalence are independent requirements. An execution protocol or JSON Schema match alone is insufficient. Experimental executions MUST use approved data and bounded budgets and MUST be able to stop. A candidate MUST be compared against a known baseline on a suitable holdout. Undefined comparisons MUST result in an inconclusive determination.

Promotion MUST bind a candidate identity and revision, an environment, verified evidence, and a separate policy identity. An implementation MUST preserve active runs and restrict new work when an active procedure regresses. Rollback MUST record its scope and reason, preserve previous evidence and exclude revoked versions. References recovered from a cache MUST be validated, owner-scoped, explicitly identified as reused and invalidated when binding or policy changes.

## Contracts

The [adaptive schemas](schemas/adaptive/) define run and experiment admission, decisions, profiles, validated reports, and audit event records. The reference API exposes owner-scoped paginated resources and authenticated Server-Sent Events. Operator actions use a separate policy API. Adaptive observations use existing 0.2 execution and artifact identifiers. The transport can replay events. Consumers MUST deduplicate and reconcile against authoritative state.

## Autonomy

| Level | Capability |
| --- | --- |
| A0 | Execute registered services |
| A1 | Discover and compose workflows |
| A2 | Design or generate candidates under an explicit policy |
| A3 | Independently build, validate and authorize deployments |
| A4 | Apply preauthorized low-risk provisioning or optimization rules |
| A5 | Manage lifecycle adaptively within explicit limits |

The reference validates a synthetic experiment and provides manual promotion and rollback. Preauthorization for automatic promotion, production experiments and autonomous lifecycle changes are reserved. Learning consists of evaluating and versioning operational evidence. Model weights and security policy remain under their own authorities.
