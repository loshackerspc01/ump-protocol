# UMP — Universal Microservice Protocol

Experimental v0.1.0-dev. A proposed interoperability contract for dynamically discovered, composed and provisioned services in intelligent systems. Not an established standard.

## Rust reference runtime

Requires Rust and Cargo. The implementation validates manifests and workflows, executes a deterministic DAG of trusted local handlers, stores JSON artifacts in memory, and emits completion events. A small HTTP/1.1 JSON binding is available for local integration; it is not a distributed scheduler or production security boundary.

```sh
cargo test
cargo run --example demo
```

## Docker

```sh
docker compose -p ump-protocol --env-file ../TrainingMesh-Rust/.env up -d --build
docker exec ump-rust curl --fail --silent http://127.0.0.1:8080/health
docker exec ump-rust curl --fail --silent http://127.0.0.1:8080/v1/capabilities
```

The ecosystem startup requires TrainingMesh to create the external
`trainingmesh-inference` and `ollama-net` networks first. AI Workspace and Agentic Mesh startup
scripts launch this UMP Compose project and wait for its health check.
UMP has no host-published port; application containers reach it as
`http://ump-rust:8080` on the internal network.

The HTTP API also accepts `POST /v1/workflows/run` with task inputs encoded as `{"kind":"literal","value":...}` or `{"kind":"ref","value":{"task":"task-id","field":"field-name"}}`. Alongside the trusted text fixtures, UMP registers `trainingmesh.models.list` and `trainingmesh.chat.completions`. It also registers `ai.models.list` and `ai.chat.completions`, which take one `request` object and route to `ollama`, `trainingmesh`, `fermion`, `llamacpp`, `openai`, `anthropic` or `gemini`. AI Workspace uses them for its model calls. For `trainingmesh`, `ai.models.list` also returns `details`, with every property of each published model (name, version, format, base model, parameters, training steps, loss, run); Agentic Mesh inherits its models from there. It fails when Training Mesh does not answer or has nothing published, so callers can tell that apart from a withdrawn model. For the other providers `details` is empty. For cloud providers the caller sends its own `api_key` with each request; UMP forwards it to that provider's fixed endpoint and does not include it in artifacts, events or errors. The key travels over plain HTTP inside the Docker network, so do not publish the UMP port. For Ollama, `thinking_level` is passed as `think`; without it, thinking is off. Unset `max_tokens` and `temperature` values are left to the provider, except that Anthropic gets a 4096-token limit because it requires one. The catalog combines published TrainingMesh models, installed Ollama models and Neutrino-2 only when the Fermion runtime is ready. Ollama IDs use `ollama/<name>`; Neutrino uses `fermion/neutrino-2` and is routed to the local Fermion server with `FERMION_API_KEY`. Models served by an optional local llama.cpp server (`LLAMACPP_BASE_URL`, default `http://mesh-llamacpp:8080`) appear as `llamacpp/<alias>` while that server answers `/v1/models`; requests are sent in OpenAI format with thinking off unless `thinking_level` is set. Qwen4-35B-A3B runs there because Ollama cannot load its sharded GGUF. TrainingMesh models route to `TRAINING_MESH_BASE_URL` on `trainingmesh-inference`. Agentic Mesh and AI Workspace submit UMP workflows for model inference. The short `trainingmesh-nano` pretraining run remains available as an experimental model.

When `TOOLAGENT_TOKEN` is set, UMP also forwards `toolagent.*` and `tool.*` to ToolAgent at `TOOLAGENT_BASE_URL` (default `https://toolagent:8080` in Compose) and lists what it offers in `/v1/capabilities`. `ToolAgent/start.sh` writes that token to `ToolAgent/.env.ump`, which Compose reads if it exists; recreate UMP after creating it for the first time. Without it, those capabilities do not exist and everything else works as before. Likewise, when `SECURITY_AGENT_TOKEN` is set, UMP forwards `security.*` to Security Agent at `SECURITY_AGENT_BASE_URL` (default `http://security-agent:8080`); its requests keep the 1 MiB limit. When `AGENT_FLOW_MAP_TOKEN` is set, UMP forwards `flowmap.*` to Agent Flow Map at `AGENT_FLOW_MAP_BASE_URL` (default `http://agent-flow-map:8080`), also with the 1 MiB limit. When `OBSERVABILITY_TOKEN` is set, UMP forwards `observability.*` to Observability Agents at `OBSERVABILITY_BASE_URL` (default `http://observability-agents:8080`), and when `WORKSPACE_UMP_TOKEN` is set it forwards `workspace.*` to AI Workspace at `WORKSPACE_UMP_BASE_URL` (default `http://saas:8000`). Both tokens come from `ObservabilityAgents-Rust/.env.ump`, written by that project's `start.sh`. When `VAULT_TOKEN` is set it forwards `vault.*` to Vault Agent at `VAULT_BASE_URL` (default `https://vault-agent:8080`); `VaultAgent-Rust/start.sh` writes it to `VaultAgent-Rust/.env.ump`. Requests that contain only ToolAgent capabilities may be up to 32 MiB, because they carry files; every other request keeps the 1 MiB limit. Large requests share 64 MiB; beyond that UMP answers 503.

UMP keeps in-memory counters of its own work: calls, failures and time per capability; calls, time and prompt and completion tokens per provider and model, as the providers report them; and HTTP requests per route and status. Labels are sanitized and each map holds at most 512 keys. `GET /v1/metrics` returns them as JSON and `GET /metrics` in the Prometheus text format (`ump_capability_calls_total`, `ump_model_prompt_tokens_total{provider,model}`, …). Both are served only inside the Docker network, like the rest of the API. The counters restart with the process; Observability Agents reads them and keeps the history.

## Transport security

With `TLS_CERT_FILE` set (Compose sets it), the runtime serves TLS 1.3 only and requires a client certificate issued by the suite's private CA (`TLS_CLIENT_AUTH=required`, the default; `optional` and `off` exist for diagnosis). The client certificate's common name identifies the calling service. Outgoing calls to delegates verify their certificates against the same CA (`TLS_CA_FILE`) and present UMP's own (`TLS_CERT_FILE`, `TLS_KEY_FILE`). `bash ../scripts/pki.sh` creates the CA and one certificate per service in `../.pki/`, outside Git; Compose mounts UMP's read-only. Without `TLS_CERT_FILE` the runtime speaks plain HTTP, which is how `cargo test` and the demo run. See `spec/UMP-0.1.md` for the binding's requirements.

## Process events

Services publish the state of their long-running work with `POST /v1/events` and each product's notification bar reads it with `GET /v1/events?user=&owner=`. Over mutual TLS the certificate, not the body, names the publishing service. Events live in memory (at most 500; finished ones are forgotten after 24 hours).

The demo normalizes text, uses a trusted local word-count fixture, and passes the first task's output to the second. It does not execute generated or untrusted code. The runtime has no durable scheduler, cross-service transport, authentication, or authorization layer yet.

- [Draft specification](spec/UMP-0.1.md)
- [Roadmap](ROADMAP.md)
- [Codex instructions](AGENTS.md)

License: [Apache License 2.0](LICENSE).
