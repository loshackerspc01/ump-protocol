# Operations, security, and recovery

## Admission and promotion

The lab authorizes exact digests built from the reviewed checkout. Review values and allowlist changes together. External registries require separately validated signature, provenance and SBOM checks bound to the digest. Require a platform-specific vulnerability review before promotion. Native-image findings in the [stabilization audit](../architecture/stabilization-audit.md) keep production gated.

For GitOps, separate environment paths and reconciler credentials. Start with render, diff and policy checks. Review exact image digests and chart versions. Apply policy before workloads, then verify migrations and readiness. A Git revert can recover the desired revision once a reconciler is configured. Check the actual schema version before resuming traffic. GitOps controllers and drift or promotion tests remain pending.

## Threat model

| Boundary | Lab enforcement | Production gate |
| --- | --- | --- |
| Unapproved image or elevated pod | Exact digest allowlist, Restricted Pod Security and ephemeral-container denial | Verified signatures, provenance and SBOM attestation enforced at admission |
| Namespace or network lateral movement | Default deny, explicit traffic paths and read-only inventory role | Independent tenant and node isolation, policy drift detection and controlled egress |
| Credential exposure | Per-service mounted files, disposable identities, redacted CI diagnostics | External manager or KMS, independently exercised rotation and revocation |
| Broker or database compromise | Broker permissions, separate DB roles, persistent outbox and integrity-checked artifacts | HA data and Kubernetes control plane, service identity transport encryption and audited access |
| Untrusted candidate code | Repository-owned workers and trusted fixtures | Independent build and execution sandboxes, verified images and a policy-driven workload controller |
| Cross-authority delegation | Optional Phase 7 direct mTLS grants and digest checks under Compose | Tenant and peer isolation across independently operated hosts |

Treat permission to create Pods, modify policy labels or ConfigMaps, and reference workload Secrets as deployment authority. Keep those grants outside tenant and application roles. Network policy uses pod labels inside this controlled namespace. The K3s test node can run trusted software in a disposable privileged bootstrap container.

## Runbooks

| Signal | Response | Verification |
| --- | --- | --- |
| Runtime unavailable | Check both replicas, readiness, EndpointSlices and PostgreSQL. Pause submissions while authoritative writes are unavailable | Retry with the original idempotency key and verify one workflow |
| Registry unavailable | Check catalog readiness and database ownership. Suspend activations until valid versions resolve | Verify an approved manifest and preserve existing version pins |
| NATS member or quorum failure | Inspect stream leadership and member health. Preserve volumes and keep surviving members running. Recover member identity before changing topology | Observe a stable leader and healthy replicas and complete a real workflow |
| PostgreSQL unavailable | Inspect PVC, readiness, errors and connection budget. Protect storage and stop writer retries during repair | Check the migrations and a committed workflow before reopening writes |
| Artifact fails integrity validation | Preserve reference metadata and restricted incident evidence. Quarantine dependent work and compare size, hash and schema | Recover trusted bytes and verify refusal of damaged bytes |
| Factory failure or quarantine | Suspend activation of the affected digest. Review independent validation, policy and approval lineage | Revoke or roll back through Factory and verify Registry resolution |
| Resource saturation | Check quota, pending pods, broker lag, DB connections and disk pressure | Scale approved workers within quota and measure queue delay and errors |
| Expired certificate | Suspend the affected peer or endpoint. Rotate through the authorized key owner and update the approved pin | Confirm the replacement succeeds and the original is rejected |
| Defective deployment | Inspect rollout status and readiness, compare the approved spec and confirm schema compatibility | Roll back to an approved Helm or Git revision. Verify rollout and a known workflow |
| Capability revoked | Apply authorized local Registry, Factory or federated policy and record the actor and scope | Verify new work cannot resolve the capability and retain the audit record |
| Data loss | Preserve unaffected volumes and evidence, and restore with independent credentials in an isolated destination | Validate workflows, artifact digests, migration lineage and new work before serving traffic |

## Backup and disaster recovery

The disposable lab stops application writers and checks that workflows and the outbox have drained. It exports a PostgreSQL custom-format dump and the object inventory, then encrypts their archive with CMS AES-256-GCM and a separate recipient key. The restore creates a second namespace with new identities and PVCs. A maintenance release starts the data services and applies migrations without starting application workloads. The restore imports the dump and verifies all restored object bytes, then starts the apps and checks the original workflow and a new run. Credentials and archive contents stay under the runner's private scratch directory, and only counts and elapsed time may be published.

This cold procedure covers the scoped database and bounded synthetic S3 data. JetStream is initialized fresh after quiescence. Active delivery state, hosted registries, external configuration and key custody require additional procedures. The backup test uses temporary keys and storage. Configure separate retention, off-site copies, encryption keys, audit and periodic drills for a real deployment. A continuously writable profile requires PostgreSQL PITR and reconciled artifact and JetStream restoration.

Measure RPO from the latest durable transaction and artifact recovered, and RTO from detection to verified application reopening. The lab records time to prepare and verify a separate namespace and confirms a known committed fixture. It does not establish a production RPO or RTO. Keep unknown external effects suspended until reconciliation.

## Observability, capacity and FinOps

Studio reports desired, ready and available Deployment replicas, digest references and observation time. Check rollout and health for immediate signals. Use an operator telemetry path for JetStream leader and lag, database connections, disk, S3 errors, artifact rejection, tail latency, resource utilization and alert delivery. Resource events and logs must omit sensitive payloads, auth headers and high-cardinality labels.

Production metrics, alert routing, policy-authorized autoscaling and contractual SLOs remain pending. Compare percentile latency at steady load and in each target failure scenario. Track queue depth, downstream database budget, storage growth, application errors and resources alongside workflow rate before raising concurrency. Track at least deployment availability, delivery success and artifact integrity as separate service indicators.

The lab provisioned no paid cloud services. Electricity, device amortization and CI quota consumption were unmeasured. For an external estimate combine measured compute-hours, GiB-month and egress with agreed rates and data services at the proposed redundancy levels. Report the workload and availability assumptions alongside each estimate.
