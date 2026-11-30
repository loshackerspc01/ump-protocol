# Operate the trusted Factory reference

The [Factory protocol](../spec/UMP-0.3.md) uses the [0.2 runtime and artifact binding](../spec/UMP-0.2.md). Run the Factory profile intentionally. Its normal operator needs Docker Engine and the Compose plugin. The build, validation, policy, control APIs and tests run in containers. The trusted engine operator performs local Docker inspection and start/stop using the restricted adapter script.

## Build, review, activate, and reuse

Use the repository root. Keep the project name consistent with the operator script. On a host with an exhausted Docker bridge pool, add a local Compose file with unused IPAM subnets and pass it to both Compose and the operator via `UMP_NETWORK_OVERRIDE`.

```sh
export UMP_PROJECT=ump-factory
ump() { docker compose -p "$UMP_PROJECT" -f compose.yaml -f compose.distributed.yaml -f compose.factory.yaml --profile factory "$@"; }
demo() { ump run --no-deps --rm -T tools python examples/factory_demo.py "$@"; }
operator() { sh examples/factory_operator.sh "$@"; }

ump up --build -d --wait
ump build tools builder validator
demo bootstrap
workflow=$(demo submit)
request=$(demo waiting "$workflow")
operator build "$request"
operator validate "$request"
demo show "$request"
```

Review the specification, image inventory, conformance and digest. Approve that specific image when ready. A pending workflow has a finite deadline. Start another workflow if the original deadline elapsed. The worker identity and its digest are shown in the result.

```sh
digest=$(demo field "$request" build image_digest)
operator approve "$request" "$digest"
operator deploy "$request"
demo result "$workflow" 1.0.0
demo result "$(demo submit)" 1.0.0
```

The first workflow waits for `factory.statistics`. After activation, the same Registry identity becomes discoverable for a new workflow. For a versioned build use `demo submit 1.1.0` and repeat the review. The newer approved binding wins for unpinned workflows. With an older version ready, `operator rollback REQUEST_ID` restores selection of the earlier version. Use `operator revoke REQUEST_ID` or `operator quarantine REQUEST_ID` to disable a binding and remove its scoped container. Use `operator retire REQUEST_ID` after revocation or rollback to close the lifecycle. Stop dynamic workers before running `ump down`. Development volumes retain evidence across restarts.

## Component responsibilities

| Component | Reference behavior |
| --- | --- |
| Capability Resolver and Designer | Compare an installed schema signature and select exact, curated equivalent, or depth-two composition. Produce a trusted statistics specification within a fixed budget |
| Factory and generator | Reconcile persistently waiting Runtime tasks, deduplicate reusable versions, publish audit events, and produce a source bundle with file hashes. Model-generated code is unavailable in this profile |
| Builder | Lease an active request, byte-compare its canonical source against the repository-owned template, verify the operator-pinned SDK, and append a reproducible layer. Use a bounded scratch space and the private registry. No source is executed |
| Validator and Scanner | Reconstruct the exact image digest before starting the offline candidate. Verify image bytes, engine isolation evidence, JSON Schema, invalid inputs, health, and independent statistical results. Generate and store a CycloneDX SBOM with Syft and inventory annotated licenses |
| Policy | Require human approval of an immutable build, validation report, settings and expiry. A denied approval is final for that request |
| Deployment Controller | Claim a stable deployment, promote approved bytes, require matching engine evidence and health, and activate a managed Registry binding in PostgreSQL |
| Docker adapter | Run only the exact saved image by its immutable engine identity. The operator's Compose context supplies the bounded networks and credential volume |

The native advisory database scan and production security gate are future work. Use an independently approved vulnerability snapshot and scanner when preparing those controls. The trusted reference reports inherited packages separately from the generated layer.

## Verification

```sh
sh tests/integration/run.sh
sh tests/distributed/run.sh
sh tests/factory/run.sh
```

The Factory suite uses disposable data and explicit test-only human approvals. It verifies real construction, image loading, isolated conformance, transport registration, workflow resume, artifact exchange, and reuse. Production approval must be performed by a human reviewing the exact image. See the [audit and evidence report](architecture/dynamic-service-factory.md).
