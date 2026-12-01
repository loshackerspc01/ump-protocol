# UMP Cognitive Integration Profile 0.4

Status: experimental profile. The [0.1 contracts](UMP-0.1.md), [0.2 workflow protocol](UMP-0.2.md), and [0.3 Factory lifecycle](UMP-0.3.md) remain independently usable. Cognitive clients compose existing operations and retain the semantics of those profiles.

## Contracts

| Schema in `schemas/cognitive` | Meaning |
| --- | --- |
| `cognitive-request`, `cognitive-budget` | Owner-scoped request, explicit privacy, source, optional provisioning and retention, bounded resources |
| `cognitive-interpretation`, `cognitive-objective`, `cognitive-decision` | Structured intent, linked objectives, acceptance criteria, constraints, evidence, alternatives and uncertainty |
| `cognitive-plan`, `cognitive-evaluation` | A versioned 0.2 DAG, declared artifacts and permissions, evaluation evidence and next action |
| `cognitive-document`, `cognitive-memory` | Explicitly authorized inputs with sensitivity and expiration |
| `cognitive-event`, `cognitive-analysis` | Operational timeline envelope and detailed sample report contract |

A conforming implementation MUST authenticate and scope each operation by principal. It MUST validate provider replies as untrusted data and admit only independently authorized plans. Workflow submission MUST use the Runtime and artifact reads MUST preserve the authorization and integrity of 0.2. An implementation that uses Factory MUST defer activation to the Factory approval policy. A missing capability is subject to authorization and the request's provisioning preference.

The request identifier MUST be idempotent for identical input under the same principal. Each plan revision MUST have its own stable identifier and execution identifier. An accepted plan MUST be durably recorded before an execution can be submitted. A replan MUST be bounded by the original request's budgets and preserve its correlation identity. Every result status MUST distinguish success, incomplete evidence and failure. Consent, evidence references, correction, deletion and expiration MUST be respected in retained context.

## Lifecycle and events

A request may progress through `RECEIVED`, `INTERPRETING`, `WAITING_CLARIFICATION`, `CONTEXT_RETRIEVAL`, `PLANNING`, `SUBMITTING`, `EXECUTING`, `WAITING_CAPABILITY`, `WAITING_APPROVAL`, `EVALUATING` and `REPLANNING`. Terminal states are `COMPLETED`, `PARTIALLY_COMPLETED`, `FAILED`, `CANCELLED` and `EXPIRED`. Runtime evaluates its own workflow states independently.

Lifecycle names and fields are enumerated in [the event schema](schemas/cognitive/cognitive-event.json). Cognitive events use 0.2 envelope version 1, with stable message and correlation IDs and optional request, session, plan and workflow IDs. An event is observational. A consumer MUST verify authority and deduplicate by message identity before materializing observations. Events MUST exclude raw prompts, source text and credentials. State transitions, validation and approvals are obtained from their authoritative endpoints.
