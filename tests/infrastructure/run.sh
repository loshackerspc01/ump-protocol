#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
root=$PWD
. infrastructure/kubernetes/lab/images.env
scratch=$(mktemp -d)
chmod 700 "$scratch"
tag=$(basename "$scratch" | tr -cd '[:alnum:]' | tr '[:upper:]' '[:lower:]')
node="ump8-$tag"
image_base="docker.io/library/ump8-$tag"
namespace=ump-lab
browser=""
forward_pid=""
proof=${UMP_INFRA_PROOF_DIR:-$(mktemp -d)}
mkdir -p "$proof"
stage=node-start

kubectl() { docker exec -i "$node" kubectl "$@"; }
k() { kubectl -n "$namespace" "$@"; }
helm() {
    docker run --rm --network "container:$node" --user "$(id -u):$(id -g)" \
        -v "$scratch:/lab:ro" -v "$root:/source:ro" \
        -e KUBECONFIG=/lab/kubeconfig "$image_base-helm:lab" "$@"
}
cleanup() {
    rc=$?
    trap - EXIT
    if [ "$rc" -ne 0 ]; then
        printf 'Infrastructure failed at %s.\n' "$stage" >&2
        kubectl get pods,jobs -n "$namespace" -o wide >&2 || true
        kubectl get events -n "$namespace" --sort-by=.metadata.creationTimestamp 2>/dev/null | tail -30 >&2 || true
    fi
    [ -z "$forward_pid" ] || kill "$forward_pid" >/dev/null 2>&1 || true
    [ -z "$browser" ] || docker rm -f "$browser" >/dev/null 2>&1 || true
    docker image rm "$image_base-browser:lab" >/dev/null 2>&1 || true
    docker rm -fv "$node" >/dev/null 2>&1 || true
    for unit in app postgres nats garage studio helm; do
        docker image rm "$image_base-$unit:lab" >/dev/null 2>&1 || true
    done
    rm -r "$scratch"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

disabled=traefik,servicelb,metrics-server
if [ "${UMP_INFRA_HPA:-0}" = 1 ]; then disabled=traefik,servicelb; fi
docker run -d --name "$node" --hostname "$node" --privileged --tmpfs /run --tmpfs /var/run \
    "$K3S_IMAGE" server --disable="$disabled" --write-kubeconfig-mode=600 >/dev/null
attempt=0
until kubectl get --raw=/readyz >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$(docker inspect --format '{{.State.Running}}' "$node")" != true ] || [ "$attempt" -ge 60 ]; then
        docker logs --tail 40 "$node" >&2
        exit 1
    fi
    sleep 2
done
stage=node-registration
kubectl wait --for=create "node/$node" --timeout=150s
kubectl wait --for=condition=Ready "node/$node" --timeout=180s
kubectl -n kube-system wait --for=create deployment/coredns --timeout=120s
kubectl -n kube-system rollout status deployment/coredns --timeout=120s
docker exec "$node" cat /etc/rancher/k3s/k3s.yaml >"$scratch/kubeconfig"

stage=image-build
docker build -f infrastructure/kubernetes/lab/helm.Dockerfile -t "$image_base-helm:lab" .
docker build -f infrastructure/docker/distributed.Dockerfile --target tools -t "$image_base-app:lab" .
docker build -f infrastructure/docker/distributed.Dockerfile --target broker -t "$image_base-nats:lab" .
docker build -f infrastructure/docker/distributed.Dockerfile --target object-storage -t "$image_base-garage:lab" .
docker build -f infrastructure/docker/postgres.Dockerfile -t "$image_base-postgres:lab" .
docker build -t "$image_base-studio:lab" studio/frontend
stage=image-import
printf '%s\n' 'images:' >"$scratch/values.yaml"
for unit in app postgres nats garage studio; do
    tag_ref="$image_base-$unit:lab"
    docker image save "$tag_ref" | docker exec -i "$node" ctr --address /run/k3s/containerd/containerd.sock --namespace k8s.io images import -
    digest=$(docker exec "$node" ctr --address /run/k3s/containerd/containerd.sock --namespace k8s.io images ls | awk -v ref="$tag_ref" '$1==ref {print $3; exit}')
    case "$digest" in sha256:*) ;; *) exit 1 ;; esac
    ref="$image_base-$unit@$digest"
    docker exec "$node" ctr --address /run/k3s/containerd/containerd.sock --namespace k8s.io images tag "$tag_ref" "$ref"
    printf '  %s: %s\n' "$unit" "$ref" >>"$scratch/values.yaml"
done
app=$(awk '$1=="app:" {print $2}' "$scratch/values.yaml")
prepare_namespace() {
    kubectl create namespace "$namespace"
    kubectl label namespace "$namespace" \
        pod-security.kubernetes.io/enforce=restricted pod-security.kubernetes.io/enforce-version=v1.35 ump.io/isolated=true
    identity="$scratch/identity-$namespace"
    mkdir -m 700 "$identity"
    docker run --rm --network none --user "$(id -u):$(id -g)" -v "$root:/source:ro" -v "$identity:/run/ump" \
        --entrypoint python "$image_base-app:lab" /source/infrastructure/kubernetes/lab/seed.py "$namespace" 3
    docker run --rm --network none --user "$(id -u):$(id -g)" -v "$root:/source:ro" -v "$identity:/run/ump:ro" \
        --entrypoint python "$image_base-app:lab" /source/infrastructure/kubernetes/lab/secret_documents.py "$namespace" | kubectl create -f -
    # Positional parameters come from the validated digest inventory.
    set --
    for unit in app postgres nats garage studio; do
        ref=$(awk -v id="$unit:" '$1==id {print $2}' "$scratch/values.yaml")
        set -- "$@" "--from-literal=$unit=$ref"
    done
    k create configmap ump-allowed-images "$@"
}

ready() {
    k wait --for=condition=Complete "job/migrate-$1" "job/bus-init-$1" --timeout=270s
    k rollout status statefulset/nats --timeout=180s
    for workload in $(k get deploy -o name); do k rollout status "$workload" --timeout=180s; done
}

client_pod() {
    sed "s|APP_IMAGE|$app|g" tests/infrastructure/client.yaml | k create -f -
    k wait --for=condition=Ready pod/integration --timeout=90s
}

stage=namespace-setup
prepare_namespace
kubectl apply -f - < infrastructure/kubernetes/policies/lab-admission.yaml
service_ip=$(kubectl -n default get svc kubernetes -o jsonpath='{.spec.clusterIP}')
control_ip=$(kubectl get node -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')
cat >>"$scratch/values.yaml" <<EOF
imagePullPolicy: Never
components:
  testWorker: true
observability:
  kubeApiCIDRs: ["$service_ip/32", "$control_ip/32"]
EOF
stage=helm-render
kube_version=$(kubectl get --raw=/version | docker run --rm -i --network none \
    --entrypoint python "$image_base-app:lab" -c 'import json, sys; print(json.load(sys.stdin)["gitVersion"])')
helm lint /source/infrastructure/helm/ump --kube-version "$kube_version" -f /lab/values.yaml
helm template ump /source/infrastructure/helm/ump --kube-version "$kube_version" \
    -n "$namespace" -f /lab/values.yaml >"$proof/rendered.yaml"
stage=helm-install
helm upgrade --install ump /source/infrastructure/helm/ump -n "$namespace" -f /lab/values.yaml
ready 1
client_pod
stage=admission
if sed 's|APP_IMAGE|docker.io/library/foreign@sha256:0000000000000000000000000000000000000000000000000000000000000000|g; s|name: integration|name: unexpected-image|g' tests/infrastructure/client.yaml |
    k create --dry-run=server -f - >"$scratch/admission-image" 2>&1; then
    exit 1
fi
grep -q 'operator-allowlisted digest' "$scratch/admission-image"
if sed "s|APP_IMAGE|$app|g; s|name: integration|name: extra-privilege|g; s|allowPrivilegeEscalation: false|allowPrivilegeEscalation: true|g" tests/infrastructure/client.yaml |
    k create --dry-run=server -f - >"$scratch/admission-privilege" 2>&1; then
    exit 1
fi
grep -q 'violates PodSecurity' "$scratch/admission-privilege"
printf 'Admission rejected an unapproved digest and privilege escalation.\n'

exercise() { k exec integration -- python tests/infrastructure/workflow.py "$@"; }
test "$(kubectl auth can-i create deployments -n "$namespace" --as="system:serviceaccount:$namespace:ump-infrastructure-reader")" = no
test "$(kubectl auth can-i list secrets -n "$namespace" --as="system:serviceaccount:$namespace:ump-infrastructure-reader")" = no
test "$(kubectl auth can-i list deployments -n "$namespace" --as="system:serviceaccount:$namespace:ump-infrastructure-reader")" = yes
exercise negative "direct database access" postgres 5432
stage=workflow
workflow=$(exercise run)
printf 'Verified workflow %s after concurrent equivalent submissions\n' "$workflow"
exercise cognitive
exercise benchmark >"$proof/benchmark.json"
stage=benchmark-single
# Keep the data services constant when comparing one and two application replicas.
for replicas in 1 2; do
    k scale deployment/runtime deployment/registry deployment/orchestrator deployment/outbox-dispatcher --replicas="$replicas"
    for unit in runtime registry orchestrator outbox-dispatcher; do
        k wait --for="jsonpath={.status.readyReplicas}=$replicas" "deployment/$unit" --timeout=90s
    done
    if [ "$replicas" = 1 ]; then
        exercise benchmark >"$proof/benchmark-single.json"
    fi
done

if [ "${UMP_INFRA_BROWSER:-1}" = 1 ]; then
    stage=browser
    docker build -f studio/tests/Dockerfile -t "$image_base-browser:lab" studio
    docker exec "$node" kubectl -n "$namespace" port-forward svc/studio-web 18088:8080 --address 127.0.0.1 \
        >"$scratch/port-forward" 2>&1 &
    forward_pid=$!
    attempt=0
    until docker exec "$node" wget -q -O /dev/null http://127.0.0.1:18088/; do
        kill -0 "$forward_pid"
        attempt=$((attempt + 1))
        [ "$attempt" -lt 30 ] || exit 1
        sleep 1
    done
    browser="$node-browser"
    # Copy a temporary lab account file into the read-only bind mount for the browser UID.
    chmod 755 "$identity/studio-test"
    chmod 644 "$identity/studio-test/accounts.json"
    docker run --network "container:$node" --name "$browser" -e UMP_STUDIO_TEST_URL=http://127.0.0.1:18088 \
        -v "$identity/studio-test:/run/ump/studio-test:ro" "$image_base-browser:lab" \
        npx playwright test --grep '@infrastructure'
    docker cp "$browser:/proof/infrastructure.png" "$proof"
    docker cp "$browser:/proof/infrastructure-mobile.png" "$proof"
fi

stage=broker-leadership
leader=$(k exec -i nats-0 -- python - <<'PYCODE'
import json
from time import monotonic, sleep
from urllib.request import urlopen

deadline = monotonic() + 35
while monotonic() < deadline:
    with urlopen("http://127.0.0.1:8222/jsz?streams=true&config=true", timeout=3) as raw:
        report = json.load(raw)
    for account in report.get("account_details", ()):
        for stream in account.get("stream_detail", ()):
            if stream.get("name") != "UMP":
                continue
            assert stream["config"]["num_replicas"] == 3
            leader = stream.get("cluster", {}).get("leader")
            if leader in {"nats-0", "nats-1", "nats-2"}:
                print(leader)
                raise SystemExit(0)
    sleep(0.5)
raise TimeoutError("No leader was observed for a three-replica JetStream stream")
PYCODE
)
printf '%s\n' "The three-replica JetStream stream reported a leader before fault injection."

# Registration and the first attempt are observed before fault injection.
stage=workload-recovery
held=$(exercise create restart-first 22)
exercise state "$held" RUNNING
started=$(date +%s)
runtime_pod=$(k get pod -l app.kubernetes.io/component=runtime -o jsonpath='{.items[0].metadata.name}')
k delete pod "$runtime_pod" --grace-period=1 --wait=false
k delete pod "$leader" --grace-period=1 --wait=false
k delete pod -l app.kubernetes.io/component=echo --grace-period=1 --wait=false
exercise benchmark recover >"$proof/benchmark-fault.json" &
benchmark_pid=$!
exercise completed "$held" "restart-first:$held" 2
printf '{"workflow_recovery_s":%s}\n' "$(($(date +%s) - started))" >"$proof/fault.json"
wait "$benchmark_pid"
k rollout status deployment/runtime --timeout=150s
k rollout status statefulset/nats --timeout=150s
exercise verify "$workflow"

stage=storage-recovery
for storage in postgres object-storage; do
    k delete pod "$storage-0" --timeout=150s
    k wait --for=create "pod/$storage-0" --timeout=150s
    k wait --for=condition=Ready "pod/$storage-0" --timeout=150s
    exercise verify "$workflow"
done
printf '%s\n' "Workflow and artifact survived PostgreSQL and object storage pod restart."

stage=scale
k scale deployment/analyzer --replicas=2
k rollout status deployment/analyzer --timeout=150s
test "$(k get deployment analyzer -o jsonpath='{.status.readyReplicas}')" = 2
exercise run
exercise benchmark >"$proof/benchmark-analyzer-two.json"

stage=helm-rollback
helm upgrade ump /source/infrastructure/helm/ump -n "$namespace" -f /lab/values.yaml --set replicas.workers=2
k wait --for=condition=Complete job/migrate-2 job/bus-init-2 --timeout=180s
k rollout status deployment/extractor --timeout=150s
test "$(k get deployment extractor -o jsonpath='{.status.readyReplicas}')" = 2
helm rollback ump 1 -n "$namespace"
k rollout status deployment/extractor --timeout=150s
test "$(k get deployment extractor -o jsonpath='{.status.readyReplicas}')" = 1
exercise verify "$workflow"
k get deployments,statefulsets -o wide >"$proof/workloads.txt"
printf '%s\n' 'CPU percent, memory, network I/O, block I/O, and process count for the K3s container.' >"$proof/resources.txt"
docker stats --no-stream --format '{{.CPUPerc}} {{.MemUsage}} {{.NetIO}} {{.BlockIO}} {{.PIDs}}' "$node" >>"$proof/resources.txt"
if [ "${UMP_INFRA_HPA:-0}" = 1 ]; then
    . tests/infrastructure/autoscaling.sh
    autoscale
fi
. tests/infrastructure/recovery.sh
backup_and_restore
namespace=ump-lab
helm uninstall ump -n "$namespace"
test "$(k get pvc -o name | wc -l | tr -d ' ')" = 5
printf 'Helm install, upgrade, rollback and PVC retention verified.\n'
