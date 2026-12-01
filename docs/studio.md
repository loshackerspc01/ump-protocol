# UMP Studio

Studio is an optional browser application for a local UMP instance. Docker Engine and Docker Compose with `up --wait` are the only host prerequisites. The desktop screens use Inter, React, TypeScript, Vite and React Flow. Nginx serves the compiled application and proxies to the FastAPI gateway. CSS custom properties hold the shared design tokens.

## Start the workspace

For a development system using Runtime, Registry and Artifact Store:

```sh
studio() { docker compose -f compose.yaml -f compose.distributed.yaml -f compose.studio.yaml --profile studio "$@"; }
studio up --build -d --wait
```

- Open `http://127.0.0.1:8076/demo` to inspect the three design fixtures.
- Open `http://127.0.0.1:8076/operate` and sign in with a Studio credential. The development operator can read the generated role-specific credentials in the private `p6-studio` volume or via `studio exec studio-api cat /run/ump/studio/developer-a.http`. Store them securely. The viewer fixture is `viewer-b.http`. The separate approver fixture is `approver-a.http`.
- Register trusted sample manifests through the existing tools command if the installation has no registered services. `studio run --rm -T tools python examples/distributed_demo.py register` uses Registry's separate operator registration credential.
- Set `UMP_STUDIO_PORT` to use a different loopback port. Set `UMP_NETWORK_OVERRIDE` for the test runner if Docker's address pools are full.

To expose the Factory, Cognitive and Adaptive integrations, include `compose.factory.yaml`, `compose.cognitive.yaml` and `compose.adaptive.yaml` before `compose.studio.yaml`, select the corresponding Compose profiles, and set `UMP_STUDIO_FACTORY=1`, `UMP_STUDIO_COGNITIVE=1` and `UMP_STUDIO_ADAPTIVE=1` for enabled services. Keep a consistent overlay set for a deployment when applying migrations. Production deployments should terminate TLS and enable `UMP_STUDIO_SECURE_COOKIE=1`, with trusted HTTPS origination configured at the local reverse proxy.

## Workflow builder

Start with a blank draft or build from registered capabilities. Select a task to edit JSON parameters, input slots, timeouts and retry limits. Connect compatible handles on the canvas or use the Dependencies form. Export and import the official workflow document as JSON. Layout and draft history stay local to Studio's own schema. Saving protects against conflicting edits, and historic content can be loaded as a new revision.

Validate before requesting execution. The gateway checks the official DAG and existing Registry bindings. The reference Factory template can wait for the approved statistics capability. Other unavailable capabilities cause validation failure. Runtime performs authoritative validation and scheduling. The workflow monitor shows the recorded state, owner-scoped event timeline, task errors and artifact contents with SHA-256 provenance.

## Factory

Open Dynamic Factory, select an owned request and inspect its candidate and independent validation. A passing build exposes its digest, validation results and a streamed SBOM download. A developer can monitor, and an approver can send an explicit decision using the separate Factory operator credential. Factory Policy validates the exact digest and records the decision. Build, independent validation execution and deployment remain in the existing Factory operator workflow. [Factory operator guide](factory.md).

## API and operations

All browser APIs are under `/api/v1/studio`. After sign-in, see `/api/v1/studio/openapi.json` for the route inventory and validation. List resources use bounded pagination. Events use a scoped PostgreSQL outbox projection with an SSE cursor. The frontend reconnects using event IDs and keeps up to 50 items. Workflow snapshots and execution state are independent of the stream. Dashboard metrics, health and artifact references come from registered or measured sources.

| Identity | Access |
| --- | --- |
| Viewer | Owner-scoped reads, including registered inventory and authorized events |
| Developer | Viewer access plus draft editing, validation, submission, cancellation and cognitive submission |
| Approver | Viewer access and explicit Factory approval delegation with a separate operator credential |

Session cookies are HttpOnly, same-site, and expire after one hour. Sign-out invalidates the persisted session. Mutations check origin and a session-bound CSRF token. The backend has neither registration, build, deployment nor Policy signing credentials. View-level controls supplement server checks. Local storage and stale sessions never activate an operational workspace.

## Verify in Chromium

```sh
UMP_STUDIO_REPORT_DIR=/tmp/ump-studio-proof sh tests/studio/run.sh
```

The runner builds the frontend and Playwright image, creates a disposable Compose project, registers fixture workers, checks the demo and operational flows, and uses only the trusted Factory template. The browser never accesses Docker. Screenshot, design reference and verification notes are in the [delivery report](architecture/studio.md).

## Federation

Apply the optional federation and Studio overlays for `/operate/federation`. The console reads the local instance's observed direct peers, their authorized capability catalog and peer events. Inspect an owned workflow to follow exact remote workflow identities, grant-backed source and result references, SHA-256 verification and reconciliation. The Builder accepts registered remote proxies with an explicit synthetic-data classification. Trust changes require the separate federation operator credential. [Federation operator guide](federation.md).
