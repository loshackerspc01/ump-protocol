# Develop a UMP worker

The Python reference SDK is `services.workers.sdk.Worker`. It starts a graceful-shutdown ASGI app, consumes a filtered JetStream durable, verifies execution grants and inputs, runs a registered pure handler, writes results through the Artifact Store, and publishes versioned progress and outcome events. It exposes `GET /healthz`. The SDK propagates W3C correlation and trace context through Registry discovery, worker events, and artifact requests. The reference emits structured logs and exposes an authenticated runtime metrics endpoint.

Start from [the worker template](../templates/worker/). Implement a pure function of `payload`, resolved dependency objects, and the attempt number. Use `ump.distributed.Retryable` for an error that is safe to retry. The SDK validates input and output against the manifest's installed contracts and avoids recomputing a ready output on a replay. Use a new service version whenever a released binding changes.

Build the local SDK base image and then the template. Use a local project name so Compose and the build name agree.

```sh
docker compose -p ump -f compose.yaml -f compose.distributed.yaml build extractor
docker build --build-arg UMP_WORKER_BASE=ump-extractor -t ump-trim-local templates/worker
```

The operator configures a dedicated broker credential, a filtered durable consumer, an artifact service identity, and an internal Compose worker service. The worker receives its own credentials under `/run/ump/identity`. Add the service to policy and consumer bootstrap before registering the manifest with the Registry operator token. Use exact schema IDs already installed in both the reference and the worker image. This template uses the installed sample text schema. The worker does not hold a registration credential.

The [JetStream profile](../spec/transport/JetStream-0.2.md) documents the transport assumptions. The [artifact profile](../spec/artifacts/0.2.md) documents grants. These requirements also apply to non-Python workers.
