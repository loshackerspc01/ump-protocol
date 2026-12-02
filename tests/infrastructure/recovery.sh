# Sourced by the lab runner after all synthetic workflows have settled.
recovery_pod() {
    sed "s|APP_IMAGE|$app|g" tests/infrastructure/recovery.yaml | k create -f -
    k wait --for=condition=Ready pod/recovery --timeout=90s
}

postgres() {
    operation=$1
    shift
    k exec -i postgres-0 -- sh -ec 'export PGPASSWORD="$(cat /run/ump/admin/password)"; exec "$@"' sh \
        "$operation" -h 127.0.0.1 -U postgres --dbname=ump "$@"
}

encrypt_snapshot() {
    docker run --rm --network none --user "$(id -u):$(id -g)" \
        -v "$scratch:/lab" --entrypoint sh "$image_base-app:lab" -ec '
        umask 077
        cd /lab
        openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=ump-disposable-recovery \
            -keyout key/operator.pem -out key/recipient.pem 2>key/generation.log
        tar -C snapshot -cf snapshot.tar postgres.dump objects.json
        openssl cms -encrypt -binary -aes-256-gcm -outform DER -recip key/recipient.pem \
            -keyopt rsa_padding_mode:oaep -keyopt rsa_oaep_md:sha256 \
            -in snapshot.tar -out snapshot.der
        rm snapshot.tar snapshot/postgres.dump snapshot/objects.json
        openssl cms -decrypt -binary -inform DER -recip key/recipient.pem -inkey key/operator.pem \
            -in snapshot.der -out recovered.tar
        tar -C restore -xf recovered.tar postgres.dump objects.json
        rm recovered.tar
    '
}

backup_and_restore() {
    stage=backup
    umask 077
    mkdir "$scratch/snapshot" "$scratch/restore" "$scratch/key"
    # The source is a disposable lab. Shut off writers before copying data.
    k scale deployment --all --replicas=0
    for pod in $(k get pods -l 'app.kubernetes.io/component notin (postgres,nats,object-storage,integration,migrate,bus-init)' -o name); do
        k wait --for=delete "$pod" --timeout=90s
    done
    test "$(postgres psql -XAt -v ON_ERROR_STOP=1 -c "SELECT count(*) FROM distributed.workflows WHERE status = 'RUNNING'")" = 0
    test "$(postgres psql -XAt -v ON_ERROR_STOP=1 -c "SELECT count(*) FROM distributed.outbox WHERE sent_at IS NULL")" = 0
    recovery_pod
    postgres pg_dump --format=custom >"$scratch/snapshot/postgres.dump"
    k exec recovery -- python tests/infrastructure/objects.py capture >"$scratch/snapshot/objects.json"
    encrypt_snapshot

    stage=restore
    start=$(date +%s)
    # Newly scoped credentials, PVCs and an empty broker. Admit app workloads only after restore.
    namespace=ump-recovery
    prepare_namespace
    helm upgrade --install ump /source/infrastructure/helm/ump -n "$namespace" -f /lab/values.yaml --set maintenance=true
    k wait --for=condition=Complete job/migrate-1 job/bus-init-1 --timeout=270s
    k rollout status statefulset/object-storage --timeout=150s
    recovery_pod
    postgres pg_restore --clean --if-exists --single-transaction --exit-on-error <"$scratch/restore/postgres.dump"
    count=$(k exec -i recovery -- python tests/infrastructure/objects.py restore <"$scratch/restore/objects.json")
    helm upgrade ump /source/infrastructure/helm/ump -n "$namespace" -f /lab/values.yaml
    ready 2
    client_pod
    exercise verify "$workflow"
    exercise run
    printf '{"objects_verified":%s,"elapsed_s":%s}\n' "$count" "$(($(date +%s) - start))" >"$proof/recovery.json"
    printf '%s\n' 'Encrypted PostgreSQL and artifact backup restored and verified in a separate namespace.'
}
