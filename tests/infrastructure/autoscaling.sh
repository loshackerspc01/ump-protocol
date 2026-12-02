# Sourced by the local lab after rollback restored one analyzer.
autoscale() {
    stage=autoscaling
    kubectl wait --for=create apiservice/v1beta1.metrics.k8s.io --timeout=120s
    kubectl wait --for=condition=Available apiservice/v1beta1.metrics.k8s.io --timeout=150s
    helm upgrade ump /source/infrastructure/helm/ump -n "$namespace" -f /lab/values.yaml \
        --set autoscaling.enabled=true --set autoscaling.maxReplicas=2 --set autoscaling.cpuTarget=50
    k wait --for=condition=ScalingActive hpa/analyzer --timeout=160s
    test "$(k get deployment analyzer -o jsonpath='{.status.readyReplicas}')" = 1
    # Generate measured CPU load in the trusted test worker, with a hard end time.
    started=$(date +%s)
    k exec deployment/analyzer -- python -c '
import hashlib
from time import monotonic

data = bytes(65536)
deadline = monotonic() + 70
while monotonic() < deadline:
    hashlib.sha256(data).digest()
    ' &
    load_pid=$!
    k wait --for=jsonpath='{.status.desiredReplicas}'=2 hpa/analyzer --timeout=120s
    k wait --for=jsonpath='{.status.readyReplicas}'=2 deployment/analyzer --timeout=90s
    printf '{"scale_up_s":%s}\n' "$(($(date +%s) - started))" >"$proof/autoscaling.json"
    exercise benchmark >"$proof/benchmark-autoscaling.json"
    k wait --for=jsonpath='{.status.currentReplicas}'=2 hpa/analyzer --timeout=60s
    k get hpa analyzer -o wide >"$proof/autoscaling.txt"
    wait "$load_pid"
    helm rollback ump 1 -n "$namespace"
    k wait --for=jsonpath='{.status.readyReplicas}'=1 deployment/analyzer --timeout=90s
    printf '%s\n' 'The metrics-backed CPU HPA reached two ready replicas within its configured bound.'
}
