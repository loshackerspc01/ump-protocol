# ADR 0005 — Trusted template provisioning and independent activation

Accepted for the local Factory profile.

## Context

Factory needs to deliver an actual new capability while preserving the distributed protocol and protecting the development host from arbitrary candidate code.

## Decision

Split persistent write authorities for Factory, Builder, Validator, Policy and Deployment Controller. Generate only a repository-owned audited template. Build an OCI image by appending deterministic file bytes to an operator-pinned SDK image. The operator manages Docker through a fixed local adapter. The Builder, Factory and workloads have no engine socket. BuildKit remains useful for building the trusted SDK from the repository with a digest-pinned base and hash-locked packages. Arbitrary Dockerfile execution, rootless or otherwise, requires a separate isolated builder.

Verify external functional responses and OCI contents before the policy role records human approval. Promote the approved manifest digest in the private Distribution registry. Deployment supplies real inspection and health evidence before Registry authorizes the capability. Runtime pins the version and digest in its existing durable binding and uses UMP 0.2 to transfer artifacts. [OCI Image Manifest](https://specs.opencontainers.org/image-spec/manifest/), [OCI Distribution Specification](https://github.com/opencontainers/distribution-spec/blob/main/spec.md).

## Consequences

The reference can exercise a real trusted-template OCI lifecycle on the local engine. The same engine administrator is trusted to report Docker evidence. Production requires an independent authenticated runtime channel, stronger isolation and production-grade signing. A future AI provider can implement the generation interface and must remain disconnected from authorization and execution.
