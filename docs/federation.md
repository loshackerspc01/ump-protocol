# Distributed Federation operator guide

Run the reproducible Compose matrix from the repository root. Docker Engine, Docker Compose, and Linux-compatible pinned OCI images are required. The harness uses the Docker CLI for orchestration. PKI generation, execution, assertions, and Playwright run in containers.

```sh
UMP_FED_REPORT_DIR=/tmp/ump-federation-proof sh tests/federation/run.sh three
UMP_FED_SKIP_BROWSER=1 sh tests/federation/run.sh two
```

The projects get separate PostgreSQL, JetStream and Garage volumes. Only the gateways share the isolated test network. The browser can use the optional loopback port `18077`. The harness provisions short-lived test credentials, removes the CA private key after issuance and cleans up volumes, networks and credentials on exit. `UMP_FED_TEST_RANGE` selects a disjoint address prefix if the test networks conflict. The test PKI is for this harness. See the [profile](../spec/UMP-0.7.md), [architecture and evidence](architecture/distributed-federation.md), and [security model](../SECURITY.md).

## Start an authorized instance

1. Provision an independent UMP installation for each trust domain. Assign a unique project, hostname, environment and region. Keep PostgreSQL, NATS, S3 and Runtime on instance-local networks.
2. Issue local leaf credentials with `serverAuth` and `clientAuth`, a SAN matching the federation DNS name, and a short lifetime. Provision the accepted signing chain, local certificate and local key into an instance-specific restricted directory. Mount those as `ca.pem`, `cert.pem`, and `key.pem`. Ensure only the designated edge and transport process can read the key. Derive the pin from the SHA-256 digest of the certificate's DER bytes.
3. Write `config.json` alongside the certificate. Supply an `identity` defined by the identity schema, a list of `exports`, per-instance execution `peer_limit` (1–8 requests per peer per rolling minute), and an explicit list of `local_owners` allowed to attest synthetic source data. Each item in `peers` is keyed by immutable peer ID and has `host`, `fingerprint`, `trust_domain`, `region`, `expiration`, `imports` and `exports`. Assign `routes` as a map of capability kind to a single approved direct peer. The two kinds are `classifier` and `analyzer`. The test [PKI generator](../tests/federation/pki.py) documents a complete example.
4. Set `UMP_FED_CONFIG` to the local directory, `UMP_FED_HOST` to the local SAN name, and `UMP_FED_NETWORK` to the name of an existing dedicated edge network. Apply `compose.yaml`, `compose.distributed.yaml`, and `compose.federation.yaml` to each project. Enable `federation-origin` for proxy workers, `federation-classifier` or `federation-analyzer` for the corresponding export worker. Optional local product profiles combine `compose.cognitive.yaml` with `compose.federation-cognitive.yaml` and `compose.studio.yaml` with `compose.federation-studio.yaml`. Register the reviewed immutable manifests through the Registry's existing independent operator credential. See [bootstrap](../examples/federation_demo.py).
5. Confirm trust by making authenticated catalog calls and reading the observed peer state before enabling executions. A capability exists in the directory only when the peer exports its exact Registry binding to the caller and the caller imports it. Run the local harness before adapting to independent hosts.

For an existing Compose project, keep its volumes and apply the migration and identity initializer before enabling new workers. Reload NATS after updating its persisted broker ACL configuration, then rerun the bus initializer to attach the new consumers. Schedule that restart with the local operator and verify the previously enabled profiles after the upgrade. The harness exercises fresh projects.

For independent hosts, provision routing and DNS in an authorized private network. Each host uses its own dedicated Compose edge network with egress to approved peer IPs and a site-specific override publishing TCP 8443 on the private interface. Limit inbound connections to named peers at the network boundary and verify the actual SAN and pin at the application boundary. Use separate certificates and state volumes on each host. Collect encrypted transport evidence, child workflow evidence and failure/recovery evidence on both hosts before projecting a production SLO.

## Administration

The local admin endpoint requires the separate federation operator bearer. The Studio token can read topology and tenant-owned execution metadata. Proxy credentials only operate against active Runtime grants. Reader and admin endpoints are reachable on local interfaces and networks only. The mTLS listener serves the peer API through a dedicated Unix socket. The gateway has no federation bridge to NATS.

Rotate a remote leaf by applying the new pinned fingerprint through `POST /federation/local/peers/{id}/rotate` with the admin credential and deploying the new cert and configuration on the remote edge. A peer pin has no overlap window. Plan for temporary unavailability during coordinated rotation. Persist the rotated pin in the operator configuration for disaster recovery. Revoke with `POST /federation/local/peers/{id}/revoke` on each authority that must withdraw access. Revocation clears the local catalog, invalidates handshakes and blocks new requests and protected reads. It is unilateral. In-flight pure executions are cancelled on a best-effort basis, and remote or independently delivered copies remain subject to the domain's retention policy.

For the federated Cognitive path set `analysis_depth: federated`, `privacy: public`, `federation_classification: public-synthetic`, and supply the attested inline text. Registry, Runtime and Artifact Store continue to enforce their local contracts. Adaptive Runtime and Factory keep their separate authorities. The reference integrates reuse and composition of already approved services. Remote creation, OCI import, model inference and Knowledge Retrieval require separately authorized capabilities and tests.

## Observability

The reference preserves W3C trace context through the child workflow. The optional `compose.federation-observability.yaml` overlay adds a local, unexposed OTLP collector. Spans carry correlation and execution identities, status, and retry counts. Leave the overlay disabled when those identifiers cannot be exported under local policy. No source or result bytes enter the span.

## Python SDK

`ump.federation.PeerTransport` is a bounded, pinned HTTPS client for the peer profile. Use the fixed operations in the specification with locally configured identities. Its returned payload is untrusted until schema and scope have been checked. `FederationClient` uses a scoped local deployment credential for snapshot, events, execution metadata, or operator calls. Application code should use its own Runtime credential for the root workflow. Reconciliation and transfer verification belong to the gateway, and clients resume events with their last accepted checkpoint.

## Phase 8 boundaries

Use independent storage backups with point-in-time restore for PostgreSQL, JetStream, Garage, and trust configuration. Recovery must preserve incoming job IDs, artifact retention, peer pins and the event inbox/checkpoint together. Test restore and active-job reconciliation before adding replication. External secret mounts, an alternate identity provider and an alternate transport can be fitted at the boundary without changing the immutable execution and transfer contracts. Before horizontal scaling, split the Unix-socket edge from the process-owned client identity with an equivalent authenticated private boundary, measure singleton/replica scheduling and retries, and validate anti-affinity, health, operational telemetry and capacity separately. Kubernetes is one possible operational binding.
