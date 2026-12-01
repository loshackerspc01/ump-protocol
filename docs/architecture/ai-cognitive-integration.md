# Phase 4 delivery and verification

## Previous profile audit

The feature branch starts from Phase 3 commit `7d9eae2`. The previous work is stacked for review. The local baseline ran each existing suite on Docker Desktop 29.10.1 on ARM64 before the cognitive overlay was added.

| Profile | Evidence | Remaining boundary |
| --- | --- | --- |
| [0.1](container-native-foundation.md) | 16 unit and 4 integration tests passed. Synchronous HTTP, PostgreSQL state, and artifact lookup stayed independent. | Development reference |
| [0.2](distributed-communication.md) | 4 workflow integration tests passed. The composed run exercised the diamond, retries, timeout, cancellation, duplicate results and broker identity ACLs. | Local JetStream and object storage deployment |
| [0.3](dynamic-service-factory.md) | 6 policy tests and the real trusted-template OCI lifecycle passed. Tests ran independent validation, exact digest approval, activation, reuse, rollback and revocation. | Native CVE data and verified isolation for arbitrary generated code are pending. |

Phase 4 uses the existing interfaces and adds an optional PostgreSQL role and schema, broker configuration for its reporter, and scoped owner credentials. Existing profile migrations remain immutable.

## Boundaries and implementation

```mermaid
flowchart LR
  U[Authenticated client] --> C[Cognitive gateway and coordinator]
  C --> DB[(Cognitive schema)]
  C --> L[Optional isolated Ollama]
  C --> E[Optional external adapter]
  E --> X[Configured HTTPS provider]
  C --> R[UMP Registry]
  C --> W[UMP Runtime]
  C --> A[UMP Artifact Store]
  C --> F[Factory status]
  W --> J[JetStream and workers]
  W --> F
  O[Authorized operator] --> F
  J --> A
  DB -. sanitized audit .-> B[Existing outbox relay]
```

`src/ump/ai.py` exposes scoped integration clients. `services/cognitive` contains the gateway, providers, context retrieval, persistence, planning, validation, coordination, evaluation, narration and interoperability. `compose.cognitive.yaml` runs the core and reporter. `compose.local-ai.yaml` and `compose.external-ai.yaml` add one isolated provider each. `infrastructure/docker/phase4/0004.sql` defines durable request, plan, timeline, document, chunk and memory storage. `spec/schemas/cognitive` holds the [eleven contracts](../../spec/UMP-0.4.md#contracts). `tests/cognitive` and `examples/cognitive_demo.py` reproduce verification. The [configuration and SDK guide](../cognitive.md) defines provider knobs and invocation.

```mermaid
sequenceDiagram
  participant U as Client
  participant C as Cognitive Core
  participant R as UMP Runtime
  participant F as Factory
  participant O as Operator
  participant A as Artifact Store
  U->>C: Submit natural-language request and source
  C->>C: Interpret, retrieve evidence, discover and validate DAG
  C->>R: Submit durable workflow identity
  R->>A: Commit normalized text
  R->>F: Resolve missing statistics capability
  C-->>U: Audit shows waiting for approval
  O->>F: Build, independently validate, approve digest and activate
  F-->>R: Compatible version and digest become available
  R->>A: Exchange and commit statistics, label and report
  C->>A: Verify artifacts and independently compute criteria
  C-->>U: Verified report and source references
  C->>C: Persist consented experience and validated procedure
```

The detailed DAG extracts and normalizes text, forks to statistics and classification, and joins in the cognitive reporter. The standard DAG reuses the four Phase 2 workers. Registry identities and versions are checked against exact approved schemas. A managed binding must have a digest. The sole permitted missing binding is the predefined Factory statistics capability with explicit opt-in. The input contracts, dependency slots, acyclicity, topology and permission set are verified outside the classifier. Runtime controls actual scheduling and artifacts.

The coordinator persists a lease before processing, transactionally records plan identity before submission, and reuses the same Runtime identifier after retry or restart. Its evaluation reports valid artifacts, exact expected counts, completeness, binding integrity and any missing steps. It submits a fresh pure workflow only after independently observed transient evidence and within the original workflow, replan and deadline budgets. One SQL assertion measures actual overlap between analysis and classification attempts.

## Memory and retrieval

| Scope | Storage and lifetime | Authority |
| --- | --- | --- |
| Working and session | Request inputs, objectives, plan, lease, model meter, state and audit records. Working source text is removed from Cognitive Core at termination. Metadata expires after seven days. | Owner only |
| Semantic | Consented text documents, chunks up to 480 characters, content digests and normalized 96-dimensional lexical feature vectors. Explicit deletion and bounded expiration. | Owner only |
| Facts and preferences | Explicit consent, sensitivity, source, confidence, expiration, correction version and deletion. | Owner only |
| Episodic and procedural | Seven-day consented evaluation summary and versioned successful DAG steps with binding signatures. | Passed evaluation and explicit owner opt-in |

Retrieval filters by owner and unexpired rows before ranking by cosine similarity. It verifies chunk SHA-256 before returning a match and checks the reconstructed document digest before analysis. It carries source ID, chunk position, timestamp, access scope, score and digest into the evidence record. Lexical vectors support a small bilingual synonym mapping. Weak or absent matches can lead to clarification. The inference adapter receives request text only. Retained procedures supply approved DAG steps, with current exact binding signatures and independent validation required on every use.

## Verification and quality

Level A is the deterministic baseline plus the independently approved Phase 3 template. A synthetic request ran extraction, normalization, retrieval, classification, statistics and reporting. The result was 11 words, 97 characters, category `long` and mean word length 7.91. All four acceptance criteria passed. The core was restarted while waiting for human approval. Runtime resumed the same workflow after deployment. The equivalent request reused the validated procedure and existing capability. The database check found one candidate, one procedure and two consented episodes.

In a second test, the analyzer container was stopped until the first workflow timed out. Exactly one replan was recorded. After the analyzer started, the second workflow completed with all criteria true, and the objective retained both evaluation IDs. This exercises actual Runtime recovery and the bounded policy.

The deterministic intent corpus scored 8/8 on the small published fixtures. Gateway coverage exercises intent clarification, cancellation, budgets, consent, versioned correction, tenant isolation, document injection as data, no audit ingress, scoped resource reads, SSE, and wire-level MCP and A2A subsets. This fixture set measures supported text intent and verifiable arithmetic. General intent and report quality require a larger corpus.

Level B ran `qwen2.5:0.5b` on Ollama 0.13.5 with standard existing capabilities. The recorded run used 94 input and 8 output tokens and one successful workflow. Ollama reported 1,682 ms for the inference call on the development host. There were zero remote API charges. This measurement describes one sample. Level C requires a verified isolation and authorization boundary for arbitrary model-generated candidate code and remains disabled.

The cognitive core and reporter each have one CPU, 256 MiB memory and 64 process slots in Compose. The optional Ollama profile uses two CPUs, 2,304 MiB and 96 process slots, with approximately 398 MB of model weights in the local volume. The development stack also needs PostgreSQL, JetStream, Garage and the existing reference API images. The default cognitive budget allows two classification attempts, up to two workflows, one replan and 180 seconds. Model usage and reserved token counters are persisted. Operator-configured remote cost estimates use micro-units. They do not replace a provider invoice.

## Threats and pending checks

| Threat | Current control | Remaining work |
| --- | --- | --- |
| Prompt and context injection | Structured intent plus independent lexical gate and allowlisted pure DAG. Retrieved data never enters a model prompt. | Broader intent and injection evaluation with real models |
| Cross-owner artifacts, memory or events | Per-owner API credentials and query scopes, Runtime and Artifact Store authorization, tests with two owners | Production identity federation, encrypted links, per-tenant storage controls |
| Replay and forged authority | Idempotent request and workflow IDs, Core takes no incoming audit events, broker ACLs, unique outbox message IDs | End-to-end signed attestations between separately administered services |
| Runaway inference, retrieval or replanning | Admission quota, limited source and artifacts, deadlines, bounded provider timeouts and reservations, container caps | Multi-replica load and sustained denial-of-service testing |
| Poisoned memory and stale procedures | Explicit user consent and correction, internal-only validated procedures, exact contract/digest revalidation | External evidence trust and revocation across independently operated stores |
| Arbitrary code or compromised operator | Fixed Phase 3 source and independent validation, protected credentials and engine socket outside Core | Strong workload isolation, separate trusted engine attestations, native dependency/CVE scans |

The test suites are functional evidence and do not constitute a new vulnerability scan. Shared PostgreSQL, internal bearer-token HTTP, local host trust and retention across the legacy artifact lifecycle limit production use. Hosted provider execution with real credentials, third-party MCP/A2A conformance, remote tool discovery, learned semantic retrieval, generic goal synthesis, multi-agent delegation, and arbitrary candidate generation remain pending.

## Phase 5 interfaces

`src/ump/adaptive.py` defines ports for ExperienceAnalyzer, WorkflowOptimizer, ProcedureEvaluator, CapabilityPerformanceAnalyzer, CostOptimizer, AdaptiveScheduler, FailurePatternDetector, RecommendationEngine and ControlledExperimentManager. They consume evaluation criteria, evidence, workflow and procedure identities, and resource meters. They emit proposed changes for review. The current reference keeps adaptation and infrastructure mutation outside these ports.
