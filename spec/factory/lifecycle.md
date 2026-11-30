# Capability, candidate, and deployment lifecycle

Each operation is correlated to the same capability request. An execution attempt retains the separate UMP 0.2 task lifecycle.

| Domain | Transitions implemented by the trusted reference |
| --- | --- |
| Capability | `REQUESTED` → `DISCOVERING` → `PROVISIONING` → `AVAILABLE`. Discovery can resolve an exact binding. Active requests can expire, fail, or be cancelled. Compatible workflows share a request for the same trusted reusable version |
| Candidate | Design and generation are audit events and an immutable source record. Builds have `BUILDING`, `BUILT`, and `FAILED` with a lease and attempt budget. Independent validation and inventory persist a passing or rejected report. A passing report awaits a human decision. Denial or failed validation keeps an image in the candidate repository |
| Deployment | `DEPLOYING` → `HEALTH_CHECKING` → `READY`. A claimed identity and container ID survive controller restart. The operator can revoke, quarantine, or roll back. A stopped, revoked, or rolled-back record can be retired |

The trusted reference stores preparation, build, validation, and approval in separate evidence records. It derives the candidate milestones from those records and exposes them in the API. A rollback disables the selected version and selects an already-running prior authorized version for future unpinned work. Already-pinned work is subject to revocation. General health degradation, graceful draining, and automated rescheduling of stopped deployments remain reserved.

## Event production

| Domain | Produced | Reserved |
| --- | --- | --- |
| Capabilities | `capability.resolving`, `capability.existing_found`, `capability.provisioning`, `capability.available`, `capability.failed`, `capability.expired`, `capability.cancelled`. Existing 0.2 Runtime emits `capability.requested` | `capability.composition_found` for an orchestrated rewrite. Resolver returns compatible proposals synchronously |
| Factory | `factory.requested`, `factory.design_started`, `factory.design_completed`, `factory.generation_started`, `factory.generation_completed` | `factory.generation_failed` for an external provider |
| Build | `build.requested`, `build.started`, `build.completed`, `build.failed` | |
| Validation and inventory | `validation.started`, `validation.completed`, `validation.failed`, `security.scan_completed`, `security.scan_failed` | |
| Policy | `policy.evaluated`, `approval.requested`, `approval.granted`, `approval.denied` | `approval.expired`. Expiry is enforced at admission and claim |
| Deployment | `deployment.requested`, `deployment.started`, `deployment.healthy`, `deployment.rolled_back`, `deployment.quarantined` | `deployment.failed` for a finalized external runtime failure |
| Services | `service.activated`, `service.revoked`, `service.retired` | `service.deprecated` |

All produced events use the persistent outbox with at-least-once delivery. Reconciliation reads committed workflow and Factory state and can recover from lost notifications. See the [factory event schema](../schemas/factory/factory-event.json).
