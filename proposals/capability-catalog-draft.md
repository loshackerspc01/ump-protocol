# Capability catalog proposal

Status DRAFT. The catalog is a future discovery profile.

A catalog entry would identify namespace, capability and service version. It would declare implementation language, contract IDs and hashes, optional OCI image and digest, license, provenance and dependencies. A permissions field would describe requested access and risk. Conformance references would identify profile, exact commit or artifact and evaluation date.

The serving catalog can advertise these facts. Execution, installation and registration each require local authorization. The consumer resolves pinned schemas, verifies the artifact and scopes credentials before invoking an admitted service. Local policy decides whether to trust a catalog or revoke a binding. Public registration and marketplace operation are separate proposals.
