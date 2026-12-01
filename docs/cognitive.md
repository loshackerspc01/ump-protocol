# Cognitive Core and AI SDK

The [0.4 profile](../spec/UMP-0.4.md) defines interoperability rules. Cognitive Core is a Python reference client. Its OpenAPI document is available from the authenticated `GET /v1/openapi.json` route.

## Reproduce the examples

Use Docker Engine and Compose with `up --wait`.

```sh
sh tests/cognitive/run.sh
```

This creates a disposable project. The runner acts as the human operator for synthetic data in CI and calls the existing Factory commands to build, validate, approve and deploy the exact OCI digest. For a manual demonstration, set `UMP_PROJECT=ump-cognitive` and `UMP_COGNITIVE_FACTORY=1`, compose `compose.yaml`, `compose.distributed.yaml`, `compose.factory.yaml` and `compose.cognitive.yaml` with `--profile factory --profile cognitive`. Use the same project name in the [Factory operator commands](factory.md). Start with `up --build -d --wait`, build `tools builder validator`, then run `tools python examples/cognitive_demo.py` with `bootstrap factory`, `ingest`, `submit DOCUMENT_ID`, `baseline REQUEST_ID` and `waiting REQUEST_ID`. Build and validate the returned Factory ID and use `approval REQUEST_ID WORKFLOW_ID` to inspect the digest. After operator approval and deployment, use `result REQUEST_ID` and `reuse REQUEST_ID DOCUMENT_ID`. Export `UMP_NETWORK_OVERRIDE` with an optional Compose IPAM overlay on a development host with exhausted default network pools.

For a real local model, provision the dedicated model volume once. Use the same pinned image and public model as the inference overlay. This is the only step that needs access to the public model registry.

```sh
docker volume create ump4-local-model
ollama_image=ollama/ollama:0.13.5@sha256:2c9595c555fd70a28363489ac03bd5bf9e7c5bdf2890373c3a830ffd7252ce6d
docker run --rm --network none --entrypoint chown -v ump4-local-model:/models "$ollama_image" 999:999 /models
docker run -d --name ump-model-preload --user 999:999 --cap-drop ALL \
  -e HOME=/tmp -e OLLAMA_MODELS=/models -e OLLAMA_NO_CLOUD=1 \
  -v ump4-local-model:/models "$ollama_image"
docker exec ump-model-preload ollama pull qwen2.5:0.5b
docker rm -f ump-model-preload
sh tests/cognitive/run.sh ollama
```

The model manifest digest is checked before inference. The test requires Ollama token usage and forbids fallback. The local Ollama cache is retained by the test runner. Upstream model and weights availability are governed by Ollama and the published model. [Ollama Chat API](https://docs.ollama.com/api/chat), [Qwen2.5 model tags](https://ollama.com/library/qwen2.5/tags).

## Client surface

`ump.ai.UMPClient` uses scoped Runtime, Registry, Artifact Store and Factory HTTP interfaces. It resolves a capability or exact version, submits a DAG, monitors and cancels it, reads authorized checksum-verified artifacts, and inspects a Factory request associated with an owned workflow. Missing-capability provisioning uses the normal Runtime wait path. The reference `planning` module shows how to construct and independently validate workflows before submission.

`ump.ai.CognitiveClient` submits a cognitive request and reads status, capabilities, contracts, artifacts, budgets and approval state. Gateway routes include `/v1/cognitive/sessions/{id}`, `/v1/cognitive/requests/{id}/clarify`, `/cancel`, `/events`, `/approval`, `/budget` and `/artifacts`. Top-level request submission is idempotent. Event polling accepts a sequence cursor. `stream=true` opts into a bounded SSE stream. Workflows already managed directly should use the [Runtime API](../spec/UMP-0.2.md). Approval remains an operator action.

## Providers and roles

| Provider | Operational surface | Data |
| --- | --- | --- |
| `deterministic` | Fixed lexical intent baseline for CI | Request text |
| `ollama` | Structured local intent inference with an image and model digest | Request text |
| `external` | Optional isolated OpenAI-compatible HTTPS Chat Completions adapter | Explicitly public request text |

The optional `compose.external-ai.yaml` profile uses `UMP_CHAT_ENDPOINT`, `UMP_CHAT_MODEL`, `UMP_CHAT_KEY_FILE` and the operator's `UMP_EXTERNAL_CALL_MICROS` estimate. Make the mounted key readable by UID 999. The adapter is the only profile container with direct egress and keeps the upstream key out of the core. Confirm endpoint data handling and configure deployment egress rules before enabling it. Budget estimates are local admission counters. The real external adapter needs environment-specific verification with a configured provider.

The interpreter gets the smallest structured inference authority. The context/research role reads authorized knowledge. The planning role sees approved contract metadata, the execution coordinator owns scoped delegation to Runtime, evaluation reads authorized evidence, and narration renders verified output. Coding authority stays in the fixed Factory template path. The reference processes one cognitive stage at a time per coordinator and permits zero recursive delegations. Remote tool discovery, delegated agents, provider-native streaming, a learned embeddings adapter, audio and general text generation are extension points. The provider ports declare optional text, tool proposal, embeddings, streaming and cancellation operations. The router rejects unsupported operations explicitly. Capability inventory exposes advertised operations and context limits. The reference includes its own audit SSE, local lexical embedding interface and owner-scoped counters at `/v1/cognitive/metrics`.

## Interoperability

Set `UMP_COGNITIVE_INTEROP=1` to enable both adapters. MCP uses stateless Streamable HTTP JSON-RPC at `/mcp` with authenticated initialization, tool listing and calls for `submit` and `status`, and an owner-scoped request resource template. Browser Origins are blocked. A2A provides an Agent Card and JSON-RPC at `/a2a` for `message/send`, `tasks/get` and `tasks/cancel`. Its demo accepts one text part and an optional data part naming the source. Both adapt to existing scopes and sizes. The test suite exercises wire requests for these subsets. Third-party client conformance, external discovery, push, server-initiated streams and multi-turn A2A continuations remain pending. [MCP 2025-11-25 transports](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports), [A2A 0.3.0](https://a2a-protocol.org/v0.3.0/specification/).
