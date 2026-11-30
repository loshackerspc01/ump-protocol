# UMP 0.1 HTTP development binding

Registry and Runtime each listen on port 8080 inside the Compose project. Discovery and execution use HTTP over the internal reference network. This binding assumes a trusted operator and trusted clients on that network. Runtime accepts those clients as a single development security domain. Clients MUST treat source IDs and artifact permission labels as metadata under this profile.

| Endpoint | Success | Rejection |
| --- | --- | --- |
| Registry `POST /manifests` | `200` with `created` and `manifest`. Repeating the same manifest yields `created: false` | `401` without the Registry bearer token, `422` for an invalid manifest, `409` when the identity already has different content |
| Registry `GET /capabilities/{capability}` | `200` with the highest numeric service version and lowest ASCII service ID on a tie | `404` if no match. Supply `service_id` and `version` together for exact selection |
| Runtime `POST /executions` | `200` with a validated terminal response. The response status distinguishes success from a recorded execution failure | `404` for missing capability, `422` for invalid input or an unavailable executable binding, `409` for conflicting reuse of a request ID |
| Runtime `GET /executions/{execution_id}` | `200` with the stored terminal response | `404` for an unknown ID |
| Runtime `GET /artifacts/{artifact_id}` | `200` with the stored JSON bytes that the response digest covers | `404` for an unknown ID |
| Each service `GET /healthz` | `200` when its dependencies are ready | `503` when Registry or the database is unavailable to the service |

The Compose tools container can read the operator token at `/run/ump/registration/token`. Pass it via the HTTP Authorization header. POST bodies use UTF-8 `application/json`. The binding returns `400` for malformed JSON, `413` for oversized input and `415` for the wrong media type. Pre-execution errors use HTTP status and a JSON `detail` field. Runtime returns `502` if discovery returns an invalid or unrelated manifest, and `503` for an unavailable Registry. Stored events are available for database inspection in Phase 1.

Use the same document and `message_id` when retrying after an uncertain response. Runtime compares parsed requests after deterministic JSON serialization, which ignores whitespace and object key order. Concurrent requests with the same ID converge on one committed terminal result. Runtime holds a database transaction during execution of the bounded, side-effect-free handler. An interrupted transaction rolls back. A later retry can start it again. An already committed request can be retrieved or replayed while Registry is offline.

The reference Runtime executes the exact bundled `normalize` version `0.1.0` manifest. Other manifests can be registered and discovered as metadata. An explicit pin allows clients to select that binding even if another version of its capability is registered. The normalizer accepts a string up to 4,096 characters. A successful result is retained until the operator resets the development database.
