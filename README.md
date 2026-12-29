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
docker compose up -d --build
docker exec ump-rust curl --fail --silent http://127.0.0.1:8080/health
docker exec ump-rust curl --fail --silent http://127.0.0.1:8080/v1/capabilities
```

The ecosystem startup requires TrainingMesh to create the external
`trainingmesh-inference` network first. AI Workspace and Agentic Mesh startup
scripts launch this UMP Compose project and wait for its health check.
UMP has no host-published port; application containers reach it as
`http://ump-rust:8080` on the internal network.

The HTTP API also accepts `POST /v1/workflows/run` with task inputs encoded as `{"kind":"literal","value":...}` or `{"kind":"ref","value":{"task":"task-id","field":"field-name"}}`. Alongside the trusted text fixtures, UMP registers `trainingmesh.models.list` and `trainingmesh.chat.completions`. These adapters call the trained model runtime at `TRAINING_MESH_BASE_URL` over the existing internal `trainingmesh-inference` network. Agentic Mesh and AI Workspace submit UMP workflows for catalog-backed inference; the trained model remains hosted by TrainingMesh. The service binds to loopback on the host and has no persistent state.

The demo normalizes text, uses a trusted local word-count fixture, and passes the first task's output to the second. It does not execute generated or untrusted code. The runtime has no durable scheduler, cross-service transport, authentication, or authorization layer yet.

- [Draft specification](spec/UMP-0.1.md)
- [Roadmap](ROADMAP.md)
- [Codex instructions](AGENTS.md)

License: [Apache License 2.0](LICENSE).
