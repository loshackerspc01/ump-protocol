# Distributed Federation implementation and verification

## Baseline

Phase 7 starts from Studio commit `a604300`. Prior phases already separate Registry and Runtime and persist message delivery and artifacts. They gate Factory deployments through independent validation and approval, confine cognitive context to its owner, and separate adaptive recommendations from actuation. Studio projects authorized operational state. Earlier phases have independent runbooks and audit records. [Studio base pull request](https://github.com/loshackerspc01/ump-protocol/pull/6).

| Phase | Baseline reproduction | Coverage |
| --- | --- | --- |
| 1 | `tests/integration/run.sh` | 16 unit and 4 integration checks |
| 2 | `tests/distributed/run.sh` | 4 integration checks and distributed DAG demo |
| 3 | `tests/factory/run.sh` | 6 contracts plus build, validation, approval, downgrade and revocation |
| 4 | `tests/cognitive/run.sh` | 16 deterministic checks plus approved provisioning and plan recovery |
| 5 | `tests/adaptive/run.sh` | 5 contract checks plus holdout, promotion and rollback |
| 6 | `tests/studio/run.sh` | 2 backend and 6 Chromium checks, including completion during a Studio outage |

The last six-job baseline head run also passed in GitHub Actions. Each profile ran in Compose with disjoint network ranges on the local Docker engine. The prior optional external model and multi-provider adapters remain outside these deterministic checks. [Baseline CI run](https://github.com/loshackerspc01/ump-protocol/actions/runs/46631181550).

## Boundaries

```mermaid
flowchart LR
  subgraph A["Instance A / domain-a"]
    studio["Studio"]
    core["Cognitive Core"]
    runtime["Runtime + local Registry"]
    a["Federation gateway"]
    data["A: PostgreSQL / JetStream / Garage"]
    studio --> a
    core --> runtime
    runtime --> a
    runtime --> data
  end
  subgraph B["Instance B / domain-b"]
    b["Federation gateway"]
    class["Independent Runtime: Classifier"]
    storageB["B: PostgreSQL / JetStream / Garage"]
    b --> class --> storageB
  end
  subgraph C["Instance C / domain-c"]
    c["Federation gateway"]
    stats["Independent Runtime: Analyzer"]
    storageC["C: PostgreSQL / JetStream / Garage"]
    c --> stats --> storageC
  end
  a <-->|"Pinned mutual TLS"| b
  a <-->|"Pinned mutual TLS"| c
```

```mermaid
sequenceDiagram
  participant R as Origin Runtime
  participant P as Origin proxy and coordinator
  participant G as Authorized remote edge and gateway
  participant W as Independent remote Runtime
  R->>P: Active grant for the normalized source artifact
  P->>G: mTLS handshake and pinned catalog
  P->>G: Delegation with idempotency key and verified source
  G-->>P: Durable remote workflow ID
  G->>W: Start the pinned child workflow
  loop Until deadline
    P->>G: Query status and resume scoped event checkpoint
    G-->>P: Authorized observed state and events
  end
  P->>G: Request terminal result
  G-->>P: Scoped artifact checksum, lineage and JSON
  P->>R: Verified local result through existing output grant
  R->>R: Aggregate completed dependencies
```

| Area | Files and authorities |
| --- | --- |
| Wire contracts | [UMP 0.7](../../spec/UMP-0.7.md), [JSON Schemas](../../spec/schemas/federation/) |
| Identity, authorization, catalog, execution and gateway API | [Federation service](../../services/federation/), [SDK](../../src/ump/federation.py), [TLS edge](../../infrastructure/docker/phase7/nginx.conf) |
| Persistence | [Migration 0007](../../infrastructure/docker/phase7/0007.sql) and read-only projections of existing workflow/task grants |
| Deployment | [Federation overlay](../../compose.federation.yaml), optional Studio and Cognitive overlays |
| Orchestration | [Cognitive planning](../../services/cognitive/planning.py), existing DAG and isolated remote workers |
| Studio | [Federation console](../../studio/frontend/src/Federation.tsx), live local event projection and per-owner remote execution view |
| Verification | [Container harness](../../tests/federation/), [Cognitive demo](../../examples/federation_demo.py), [Playwright](../../studio/tests/federation.spec.ts) |

The local project adds a local Federation API, a peer gateway/reconciler, and an mTLS Nginx edge. The origin starts two proxy workers. Exporters start only their individually authorized workers. The fixture assigns each domain its own leaf certificate and trust list. The example CA signs test certificates for every domain and is insufficient by itself to grant peer access.

## Design comparison

Figma MCP supplied the System Overview frame's context and rendered screenshot and the file's page inventory. It defines three Studio reference frames with a shared 1440 × 960 desktop layout, 224 px sidebar, 24 px workspace padding, 400 px graph area, Inter and centralized colors. The file has no Federation frame. The new screen applies the same shell, metric cards, graph nodes, edge renderer, inspector, status and timeline components to live UMP data. Its federation-specific composition has a three-card metrics row, direct peer links, authorized capability directory and workflow lookup. Peer status and live transfer lineage were added for the operational model. [Official Figma reference](https://www.figma.com/design/8zBXvLCBoqdz9UZiuLNJZb?node-id=1-21).

## Threat model and guarantees

- A signer may issue other valid leaves. The receiving gateway checks the exact authorized pin and its configured trust domain, target and expiration. The client checks SAN, chain and leaf pin before sending a body. The edge overwrites certificate headers and the backend is on a private Unix socket. [Python TLS reference](https://docs.python.org/3.11/library/ssl.html), [Nginx TLS and proxy configuration](https://nginx.org/en/docs/http/ngx_http_ssl_module.html).
- A compromised allowed peer cannot claim a third identity, use the local admin endpoint, route another hop, inspect another peer's execution or access the Registry, Runtime, storage or bus networks directly. It can misuse its own attested grant within the configured peer limits. Infrastructure-level traffic flooding and compromised issuers, operators or data attestations need controls external to this profile.
- Transfer checks constrain canonical bytes, content type, size, schema, classification, provenance and destination. The reference trusts each approved domain to enforce deletion and protect already authorized data. The temporary gateway body is stripped after accepted submission or terminal completion. Durable local Runtime and Artifact Store policies apply to their own copies.
- The durable acceptance record prevents a replay from scheduling a second child workflow under the same peer key. It does not prove purity of arbitrary external services. Stable scoped identities and bounded retries are required. A terminal error may leave an independently completed pure result at its owning peer.
- Revocation takes effect at the enforcing domain and invalidates prior handshake state. The layer cannot recall data already delivered. A restarted gateway resumes queued records from PostgreSQL. Restoration after loss of the state volume requires backup and coordinated recovery.
- No private model service or discovery network is introduced. This repository-level review and the security probes do not constitute a production penetration test or dependency audit.

## Verified scope and limitations

The reference supports a single directly approved route per capability with an exact destination, version and region. It retains classification, local budget and dependency validation. The Builder can add a registered remote proxy and mark its input explicitly. It does not provide a cross-domain destination picker or arbitrary user-defined fallback. Studio uses its server-selected local authority, peer inspection and owner-scoped lineage. It has no external account federation or browser trust administration.

Adaptive Runtime continues to govern local changes. The reference does not add adaptive route promotion, distributed model inference, remote queryable memory, remote code generation/deployment, alternate trust models, or an independent transport binding. CPU/memory observations come from container sampling rather than a remote resource ledger. Time, capacity and numeric results depend on the development machine and fixture. See the [operator guide and Phase 8 boundaries](../federation.md).

## Test evidence

The local lab uses separate Compose projects on one Docker Engine. Both Compose scenarios exited with status 0 at implementation revision `615b57e`. The two-instance run composed both approved services on B. The three-instance run discovered classifier on B and analyzer on C. B could not execute or retrieve results on C with its valid development-CA certificate. A retained access to C throughout the partition.

The three-instance run stopped B's HTTPS edge after a successful workflow. C completed while B was queued. After restarting A's federation gateway and restoring B's edge, A completed original workflow `a0010791-3220-551a-b5f8-6a6e7da73198` with three classifier retries and the same C result. The test permits one root workflow and verifies the original identity, terminal remote workflow IDs, mTLS-bound scope, canonical checksums, and the persisted event checkpoint.

Five contract checks and nine runtime boundary denials passed. The mTLS probe exercised a wrong server pin, forged proxy headers with no client cert, replay and expired handshakes, private classification, excess delegation, wrong origin, altered checksum and conflicting idempotency key. Repeating a valid request returned the same child workflow ID. Cancelling a separate accepted request denied result access. Pin rotation rejected the old binding and revocation removed B's capabilities. Cross-owner reads returned 404.

### Single-engine benchmark samples

| Scenario | End-to-end | Verified application bytes | Remote retries |
| --- | ---: | ---: | ---: |
| Local comparison in the two-instance suite | 3.170 s | 0 | 0 |
| Two instances | 4.510 s | 267 | 0 |
| Local comparison in the three-instance suite | 3.159 s | 0 | 0 |
| Three instances | 4.643 s | 267 | 0 |
| Three instances with B interrupted and A's gateway restarted | 9.704 s | 267 | 3 |

End-to-end time uses Cognitive Core request creation and terminal timestamps. The local comparison uses the standard local DAG. Federation adds normalization and the remote delegation path, so the difference is an application-level comparison. In this fixture the local path took less time. Federating is useful when the authorized capability or compute is available only in another domain.

The two-instance sample measured 12.06 ms for TLS plus authenticated protocol negotiation, 18.37 ms for an authenticated catalog request, and 1.661 s and 1.654 s for the remote branches. The three-instance sample measured 14.50 ms for TLS plus authenticated protocol negotiation and 23.58 ms for an authenticated catalog request. The two remote branches took 1.602 s and 1.601 s without an outage. A batch of three concurrent workflows completed in 9.434 s, approximately 0.318 workflows/s. Individual durations were 4.530 s, 9.334 s and 6.755 s.

The three gateway processes sampled 4.39%, 0.85% and 3.17% CPU, and 50.98, 50.29 and 50.13 MiB of memory respectively. In the two-instance run the processes sampled 2.07% and 0.61% CPU and 50.21 and 50.46 MiB. These are point samples from `docker stats`. Byte counts cover canonical inputs and outputs, excluding TLS and protocol overhead. The workload used deterministic local services and no metered inference. The harness has no pricing model for operator time, infrastructure or CI minutes.

Use the [container harness](../../tests/federation/run.sh) to reproduce the local test matrix and export Chromium screenshots. Independent hosts, physical residence, production resource accounting, the optional OTLP collector overlay and production-scale load remain unverified.

### Browser verification

Containerized Chromium passed the end-to-end case in 4.2 seconds at implementation revision `615b57e`. The test used the real Studio sign-in, peer catalog and authorized event feed. It opened a completed result with its SHA-256 and separately confirmed a 404 for the same workflow when signed in as the other owner. The desktop assertions confirmed the 224 px sidebar, 24 px main inset and 400 px canvas from the official reference. At 390 px width there was no horizontal page overflow and axe returned zero violations for the tested WCAG A/AA tags. [Desktop capture](../images/federation/desktop.png), [mobile capture](../images/federation/mobile.png).
