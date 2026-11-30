# Security model

The Factory reference deploys repository-owned deterministic templates on a trusted development engine. Approved slots carry only their own NATS and artifact credentials. Workloads cannot publish another service's outcome, self-register, write approvals, or access a Docker socket. Keep the Compose networks private and the operator tools available only to the engine administrator.

The separate Factory roles write requests, builds, validation, approvals, and deployments. The user must approve an exact OCI manifest digest and its independent evidence. Authorization covers the source and specification hashes, base identity, config and validation digests, permitted environment, and expiry. An HMAC is a local attestation backed by a dedicated key volume. Reviewers can independently inspect the durable decision and OCI image. The operator adapter is part of the trusted computing base and supplies engine inspection evidence.

Trusted candidates run as UID and GID 999, with a read-only root filesystem, a bounded temporary filesystem, no host namespaces or capabilities, resource caps, and private networks. Validator reconstructs the exact OCI digest independently from the pinned SDK and the trusted recipe before import or execution. The independent conformance container receives no workload credentials and runs on a separate validation network. The builder assembles OCI bytes and never executes a candidate or a submitted Dockerfile.

Treat Docker restrictions as defense in depth. Before enabling a real generation provider, require a dedicated stronger execution boundary such as audited gVisor, Kata Containers, or a VM. Require authenticated encrypted transport, verifiable image signatures, independently versioned vulnerability data and policy, and runtime audit before admitting untrusted code. The development profile keeps that mode disabled.

Report security issues through the [repository Security area](https://github.com/loshackerspc01/ump-protocol/security). Keep credentials and deployment details out of public reports.
