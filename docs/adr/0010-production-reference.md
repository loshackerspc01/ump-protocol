# ADR 0010 — Container-native infrastructure reference

Status — accepted for the restricted Kubernetes lab. Production adoption requires a separate decision.

Keep Docker Compose as the smallest reproducible scope. Introduce an optional Helm chart that reuses the API services, schema migrations, database permissions, worker contracts, artifact validation and transport implementation. Route Kubernetes workload observation through a read-only adapter and the existing Studio session. Runtime, Cognitive Core, Factory and the browser remain free of Kubernetes credentials.

The lab uses local PVCs and one K3s control plane. Runtime, Registry, scheduler and dispatcher run as replicated processes. JetStream can use three replicas. PostgreSQL and Garage each use one stateful workload. They share the same physical host.

Use a namespace-scoped exact digest allowlist for locally built trusted images and enforce Kubernetes Restricted Pod Security. A deployment authority controls pod creation, namespace labels, allowlist and secret references. Arbitrary candidate code and signed promotion require independently verified controls.

Keep implementation technologies outside the normative wire contracts. Another deployment can replace components while preserving the [conformance obligations](../../spec/UMP-0.8.md). See the [operator guide](../production/kubernetes.md) and [threat model](../production/operations.md).
