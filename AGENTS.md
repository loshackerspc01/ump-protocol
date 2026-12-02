# UMP development instructions

Read [the protocol draft](spec/UMP-0.1.md), [the roadmap](ROADMAP.md), the [distributed profile](spec/UMP-0.2.md), the [Factory profile](spec/UMP-0.3.md), the [Cognitive profile](spec/UMP-0.4.md), the [Adaptive profile](spec/UMP-0.5.md), the [Studio profile](spec/UMP-0.6.md), the [Federation profile](spec/UMP-0.7.md), and relevant [ADRs](docs/adr/) before making changes. Keep normative contracts language-, AI-, transport-, and infrastructure-independent. Treat Python and Docker Compose as reference implementations. Reuse open standards and keep the Apache 2.0 license.

- Keep the architecture container-native, API-first, event-driven, modular, and observable. Run operational components and tests in OCI containers. Use Compose for development and preserve the ability to replace the orchestrator.
- Separate discovery, workflow scheduling, transport, artifact storage, policy, and deployment. Pin compatible service versions. Keep a published service identity immutable.
- Validate manifests, messages, inputs, and outputs at trust boundaries. Commit verified results and related events together before dependent work begins. Design for duplicate delivery, bounded retries, and recovery. Propagate correlation and trace context.
- Use individual identities, scoped credentials, least privilege, segmented networks, resource limits, non-root processes, and auditable decisions. Keep secrets out of code, images, and logs. Treat service output as data.
- Require independently verified builds, policy authorization, and strong isolation before enabling generated code. Keep the container engine socket outside the AI core, Factory, and service containers. Generated services may never grant themselves permissions or registration.
- Keep changes small and backward-conscious. Update contracts and tests together. Pin dependencies and their hashes. Add infrastructure only when the active phase requires it.
- Run `sh tests/integration/run.sh`, `sh tests/distributed/run.sh`, `sh tests/factory/run.sh`, `sh tests/cognitive/run.sh`, `sh tests/adaptive/run.sh`, and `sh tests/studio/run.sh` before reporting completion. Record actual results and any skipped checks. Distinguish adapter interfaces from operational integrations.
- Work on a feature branch. Preserve main and avoid force pushes. Require authorization to publish releases or public images.
- Keep cognitive inference separate from authorization. Verify the deterministic cognitive suite in CI and record real model checks separately.
- Keep proposal, validation, and promotion authorities separate. Use measured, scoped evidence and report unknown resource metrics explicitly.
- Keep demo fixtures isolated from operational Studio actions. Validate submissions against UMP contracts and delegate authorization to independent authorities.
- Keep federation optional and deny transitive trust. Accept peer endpoints, class and region policy, and certificate pins only from authorized local configuration. Run `sh tests/federation/run.sh three` and the two-instance matrix when changing the profile. Record single-engine and multi-host results separately.

- Keep Helm scoped to the lab while production gates remain open. Use `sh tests/infrastructure/run.sh` for changes to Kubernetes, admission, recovery and operational inventory. Publish redacted diagnostics and synthetic evidence only.
