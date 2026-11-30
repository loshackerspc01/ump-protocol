# UMP 0.3 Factory profile

Factory adds a capability provisioning protocol to the [UMP 0.2 execution profile](UMP-0.2.md). A generated service executes the existing 0.2 task and artifact contracts after registration. Factory events use the 0.2 envelope on `ump.event.factory.<message_type>`. Their [concrete schema](schemas/factory/factory-event.json) adds the provisioning request ID and, when applicable, the originating workflow, task, and image digest.

## Resolution and design

A [resolution request](schemas/factory/factory-resolution.json) specifies a capability, input and output schemas, dependency slots, and an optional exact version. Prefer existing compatible bindings, then policy-curated equivalents and bounded compositions. A composition is a proposal for the caller. It must obey the same DAG and authorization rules as any other plan. An exact pin is immutable for the lifetime of a workflow. Schema identifiers must resolve in the local catalog. Semantic suggestions must pass the same checks.

A [capability request](schemas/factory/factory-request.json) includes identity, a stable request ID, scope, correlation, requirements, an expiry, resource limits and budgets. A [service design](schemas/factory/factory-design.json) adds a manifest, template, risk classification, and health, artifact, and failure policies. A design MUST stay within the requested permissions and constraints. Authorization is independent of request ownership and generation.

## Evidence and activation

The builder records both the OCI manifest digest and image config digest, the base image identity, and the immutable source bundle. An independent validator MUST bind its functional and security report to the exact OCI digest. A promoted image MUST be byte-for-byte identical by manifest digest to the validated image. The [approval contract](schemas/factory/factory-approval.json) binds the request, image, config, base, source bundle, specification, report, runtime environment, policy version, reviewer and expiry. A new digest or environment requires a new decision.

The deployment authority MUST verify the approval, inspection evidence, service identity, and transport readiness before Registry makes a binding discoverable. Runtime MUST re-resolve and pin that authorized binding before dispatch. A lifecycle event announcing availability conveys information. Execution authorization comes from the active binding and an attempt-specific artifact grant.

Revocation removes the binding from discovery and invalidates in-flight result application for that image. Builder, Validator, Policy, and Deployment Controller maintain separate evidence and authority. See the [lifecycle profile](factory/lifecycle.md), [reference operating guide](../docs/factory.md), and [security model](../SECURITY.md).
