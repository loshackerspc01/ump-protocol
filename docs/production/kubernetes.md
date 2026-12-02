# Kubernetes reference

Run the lab with Docker Engine or Docker Desktop and an engine that supports privileged Linux containers. The disposable K3s container needs those privileges. UMP pods run under Restricted Pod Security. The lab publishes no host ports, images, releases or cloud resources.

```sh
git checkout feature/production-infrastructure
UMP_INFRA_PROOF_DIR="$PWD/../ump-infrastructure-proof" sh tests/infrastructure/run.sh
```

The script builds and imports digest-pinned UMP images, creates a namespace and disposable identities, enables admission, renders the Helm release and tests real services. Helm, kubectl, Chromium and application tests run in containers. The lab uses the Dockerfile's `tools` stage for the integration driver and trusted fault fixture. The script removes the disposable node and local tags on exit. Set `UMP_INFRA_BROWSER=0` for backend-only diagnostics. CI enables Chromium and the metrics-backed HPA experiment. Set `UMP_INFRA_HPA=1` to reproduce CPU scaling locally. The test uses a bounded CPU load in the trusted analyzer and waits for real Kubernetes metrics and readiness.

| Profile | Installation | Failure domain and scope |
| --- | --- | --- |
| UMP Local | Docker Compose | One engine. Existing development and regression reference |
| UMP Cluster | Helm on local K3s | One virtual Kubernetes node and one physical host. Pod replacement, bounded scaling and broker member replacement |
| UMP Production | Design under review | Independent nodes, HA data services, verified images and exercised release, failover and restore policies required |
| UMP Federated | Phase 7 direct mTLS profile | Two and three Compose authorities exercised on one engine. Kubernetes federation and physical separation remain pending |

The chart targets Kubernetes 1.35–1.36. The lab pins K3s 1.36.6. Confirm CNI policy enforcement and current compatibility before any cluster upgrade. [K3s networking](https://docs.k3s.io/networking/networking-services) · [Kubernetes Pod Security Standards](https://kubernetes.io/docs/concepts/security/pod-security-standards/)

## Topology

```mermaid
flowchart LR
  operator[Lab operator] -->|Loopback browser| studio[Studio web and API]
  studio -->|Scoped read| inventory[Infrastructure API]
  inventory -->|TLS, namespace Deployments list| k8s[Kubernetes API]
  studio --> runtime[Runtime ×2]
  runtime --> registry[Registry ×2]
  runtime --> pg[(PostgreSQL PVC)]
  registry --> pg
  pg --> dispatcher[Outbox dispatchers ×2]
  dispatcher --> bus[(JetStream ×3)]
  bus --> workers[Version-pinned workers]
  workers --> bus
  bus --> planner[Orchestrators ×2]
  planner --> pg
  planner --> artifacts[Artifact Store]
  workers --> artifacts
  artifacts --> pg
  artifacts --> garage[(Garage S3 PVC)]
  cognitive[Cognitive Core, optional] --> runtime
```

## Install against an existing lab cluster

1. Use an isolated namespace with a trusted pod deployer. Enable Restricted Pod Security and CNI policy enforcement. Apply the admission policy with an authorized operator. Keep disposable credential inputs in private temporary storage.
2. Build the images from the pinned Dockerfiles. Load the images into the node or configure an authorized private registry. Set chart values to the exact image references and create the operator-owned `ump-allowed-images` ConfigMap from the same inventory.
3. Create namespace credentials following the lab initializer. If using the optional Studio inventory adapter, configure `observability.kubeApiCIDRs` with only the necessary Kubernetes API service and control-plane addresses. Application Services default to ClusterIP.
4. Render and lint. Install with `helm upgrade --install ump infrastructure/helm/ump -n ump-lab -f LAB_VALUES.yaml`. Wait for migration, bus initialization and rollout. Verify a known DAG and retrieve its result with an authorized Artifact Store request.

The tracked runner implements these steps and writes the rendered manifests for inspection. The published render excludes Secret values and the kubeconfig remains in private temporary storage.

## Resources and updates

The chart caps configured replica counts at five. The analyzer is the sole HPA target. HPA is off by default and requires resource metrics. The default lab claims seven GiB of storage. Treat local-path sizes as a request budget separate from measured consumption and enforced quotas.

Application containers have explicit resource requests and limits, use default seccomp, drop Linux capabilities and disable privilege escalation. Each workload receives only its declared credentials. The inventory adapter uses TLS and a namespace role limited to listing Deployments. Approver access to Studio gates this inventory in the lab.

Pod disruption budgets protect replicated workloads from certain voluntary disruptions. Scheduling favors spreading replicas when hosts are available. PostgreSQL and Garage each use a single workload. Retained volumes and a separate restore test cover different failure modes.

Keep chart values and exact image references in reviewed version control. Review and verify readiness, the artifact hash and a real workflow after each update. Helm rollback restores manifests and values. Database migrations must remain compatible with the rollback window. Use `maintenance=true` only in an isolated recovery namespace to initialize data services and migration roles before admitting application workloads.
