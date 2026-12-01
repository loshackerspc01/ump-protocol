# UMP Studio delivery and design verification

## Prior profiles

The Studio branch started at Adaptive Runtime commit `4322535`. The baseline audit ran the earlier suites in separate Compose projects on Docker Desktop 29.10.1 with Linux ARM64 containers.

| Profile | Container evidence |
| --- | --- |
| 0.1 | 16 unit and 4 integration tests passed, including persistence |
| 0.2 | 4 workflow tests passed, plus restart and broker and artifact checks |
| 0.3 | 6 tests and the independent trusted-template build, approval and deployment cycle passed |
| 0.4 | 16 cognitive tests plus the signed-off Factory, restart, reuse and replanning scenarios passed. The real Ollama check also completed without fallback |
| 0.5 | 5 tests plus controlled experiment, authorized promotion, verified reuse and rollback passed |

These profiles retain their own contracts and controls. Studio uses the existing Factory template and sends decisions to the independent Policy Engine.

## Design implementation

Figma MCP returned context, component definitions and renderings for each of the three frames. The reference uses a 1440 × 960 desktop canvas with a 224 px sidebar, 24 px workspace padding, 400 px graph canvases, Inter and the documented palette. The three frames contain no exported image or SVG assets. The implementation bundles Inter locally and renders nodes, edges and controls from React components. [System Overview](https://www.figma.com/design/8zBXvLCBoqdz9UZiuLNJZb?node-id=1-21), [Visual Workflow Builder](https://www.figma.com/design/8zBXvLCBoqdz9UZiuLNJZb?node-id=1-133), [Dynamic Service Factory](https://www.figma.com/design/8zBXvLCBoqdz9UZiuLNJZb?node-id=1-227).

| Reference | Shared UI and behavior | Differences |
| --- | --- | --- |
| System Overview | Sidebar, NavigationItem, MetricCard, ServiceNode, ArtifactEdge, ServiceInspector, EventTimeline | Operational health and owner counts replace illustrated numbers. Declared edges remain labeled. Real events paginate by cursor. |
| Visual Workflow Builder | WorkflowNode, ArtifactEdge, ServiceInspector and status indicators | Operational draft tools, accessible dependency selectors, graph controls, validation errors and the execution view extend the design. Coordinates remain separate from workflow JSON. |
| Dynamic Service Factory | FactoryStage, ApprovalPanel and StatusIndicator | Operational request selector, complete digest, evidence and explicit credentialed confirmation extend the design. The browser delegates approval; deployment uses the existing operator path. |

The demo preserves the reference composition at 1440 px. A browser captures fractional typography and 1 px border and handle positions slightly differently from Figma. At smaller widths, the columns stack and navigation reflows. Graph authoring, status feedback and keyboard focus extend the static reference. A diagnostic empty state replaces unavailable operational data.

## Implementation

```mermaid
flowchart LR
  Browser[Chromium or user browser] --> Web[Containerized frontend]
  Web --> API[Studio gateway]
  API --> DB[(Studio sessions and revisions)]
  API --> Read[Narrow read projections]
  Read --> DB2[(Committed UMP state and outbox)]
  API --> Runtime[UMP Runtime]
  API --> Registry[UMP Registry]
  API --> Artifact[UMP Artifact Store]
  API --> Factory[UMP Factory]
  API --> Policy[Independent Factory Policy]
  API --> Cognitive[Cognitive Core]
  API --> Adaptive[Adaptive Runtime]
```

`studio/frontend` contains the React and TypeScript application, central token sheet and Nginx image definition. `services/studio` contains session, validation and projection adapters. `infrastructure/docker/phase6/0006.sql` adds Studio's isolated persistence and SQL read views. `compose.studio.yaml` defines the optional frontend and gateway. `studio/tests` and `tests/studio` contain the pinned Chromium test container, browser scenarios, contract tests and SQL checks. The [profile](../../spec/UMP-0.6.md) documents interoperability. The [user and operator guide](../studio.md) covers routes and scope.

```mermaid
sequenceDiagram
  participant U as Developer in Studio
  participant S as Studio gateway
  participant R as Runtime
  participant F as Factory
  participant P as Approver and Factory Policy
  U->>S: Save a revision and request execution
  S->>R: Validate and submit the official workflow
  R->>F: Request compatible missing capability
  R-->>S: Commit workflow and task events
  S-->>U: Stream owner-scoped events and artifact references
  P->>F: Review built digest and independent evidence
  P->>P: Record decision for the exact digest
  F-->>R: Activate and register the capability
  R-->>S: Publish completed workflow and verified report
```

## Security and scope

| Threat | Control | Remaining boundary |
| --- | --- | --- |
| Cross-owner disclosure | Server-side owner filtering and upstream checks for workflows, artifacts, Factory and events | Production tenancy and external identity |
| Session abuse and forged action | Expiring hashed sessions, secure cookie option, same-origin and CSRF checks, limited concurrency | Production TLS termination and distributed rate limiting |
| Self-approval or stale build | Separate approver session and operator credential, exact image digest, independent evidence and Policy verification | Additional enterprise role and credential adapters |
| Unsafe artifact or event rendering | React text rendering, restrictive CSP and bounded sanitized event metadata | Production audit retention and adversarial browser coverage |
| Replayed event or execution | Stable message and submission identity, cursor, deduplication, committed revisions | End-to-end tenant-specific event archival |
| Host or policy escalation | Independent production services, no Docker socket or signing credentials in Studio | Controlled deployment inspector and production vulnerability scan |

The local instance contract is extensible for federation. Remote connections, active container management, graphical promotion of adaptive suggestions, production RBAC, general system CPU and memory and arbitrary Factory source generation remain pending. The operational interface surfaces those limits through availability, returned evidence and documented administrative boundaries.

## Chromium captures

| System overview | Visual Workflow Builder | Dynamic Service Factory |
| --- | --- | --- |
| [Desktop PNG](../images/studio/overview.png) | [Desktop PNG](../images/studio/workflow.png) | [Desktop PNG](../images/studio/factory.png) |

The [mobile capture](../images/studio/mobile.png) shows the 390 px layout. The captures are browser output from compiled containers. The Figma renders were used only as comparison targets. Pixel geometry assertions confirmed the sidebar width, heading origin and both graph canvas heights. Chromium with reduced motion and keyboard navigation passed the included Axe checks for the mobile overview. This is scoped accessibility evidence.

## Browser benchmark and dependency audit

Local 1440 × 960 Playwright runs measured navigation through visible graph and PNG capture at 488–574 ms for Overview with five nodes, 425–469 ms for Workflow Builder with four nodes, and 418–452 ms for Factory. These development samples include browser test and capture time. Larger graph performance, long-running event throughput, and production latency budgets require separate measurements.

The npm registry audit reported zero known advisories across the locked frontend runtime dependency graph in the audit run. The independent Factory validation includes its CycloneDX inventory and isolates candidate execution. General OCI image and native dependency CVE scanning remain pending.

## Integrated Compose results

Two Studio unit tests and six Chromium scenarios passed in the local full stack. The operational suite checked rejected sign-in, owner isolation, CSRF, official DAG and cycle validation, import and export, durable revisions, authorized event replay, artifact integrity and consent-limited navigation. The demo expected zero operational API requests. The accessibility check used the mobile Overview, keyboard focus and reduced motion.

A second workflow reached a real pending `factory.statistics` dependency. Factory independently built the trusted OCI template and exposed its validation and CycloneDX inventory. Studio denied the developer's approval call and an approver's stale digest. The separate operator credential authorized the exact validated image through Factory Policy. After deployment, PostgreSQL confirmed that the original workflow had completed while both Studio services were stopped. After restart, Chromium inspected the verified report and confirmed that Registry exposed `stats-v1`. The execution graph reuses the saved draft layout, and the SQL test verifies that the completed workflow stays linked to that revision. [Policy approval](../images/studio/operational-approval.png), [resumed execution](../images/studio/operational-execution.png).
