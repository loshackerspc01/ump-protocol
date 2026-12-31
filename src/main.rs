use serde::Deserialize;
use serde_json::{json, Value};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, OnceLock};
use std::time::Duration;
mod events;
mod metrics;
mod tls;

use std::time::Instant;
use ump_protocol::{Handler, InputValue, JsonType, Manifest, Provisioner, Runtime, Task, UmpError};

const MAX_BODY_BYTES: usize = 1_048_576;
const MAX_PROVIDER_RESPONSE_BYTES: u64 = 8 * 1024 * 1024;
/// Tool tasks carry the files they work on.
const MAX_TOOL_BODY_BYTES: usize = 32 * 1024 * 1024;
/// Memory shared by all the large requests being served at once.
const MAX_LARGE_BYTES_IN_FLIGHT: usize = 64 * 1024 * 1024;

static LARGE_BYTES_IN_FLIGHT: AtomicUsize = AtomicUsize::new(0);

static HTTP_CLIENT: OnceLock<reqwest::blocking::Client> = OnceLock::new();

fn http_client() -> Result<reqwest::blocking::Client, UmpError> {
    if let Some(client) = HTTP_CLIENT.get() {
        return Ok(client.clone());
    }
    let builder = reqwest::blocking::Client::builder()
        .timeout(Duration::from_secs(600))
        .redirect(reqwest::redirect::Policy::none());
    let builder = match tls::Files::from_env() {
        Some(files) => tls::client(builder, &files).map_err(|e| {
            UmpError::HandlerFailed(format!("HTTP client could not load its TLS identity: {e}"))
        })?,
        None => builder,
    };
    let client = builder
        .build()
        .map_err(|_| UmpError::HandlerFailed("HTTP client could not be initialized".into()))?;
    let _ = HTTP_CLIENT.set(client.clone());
    Ok(HTTP_CLIENT.get().cloned().unwrap_or(client))
}

fn provider_failure(provider: &str, detail: &str) -> UmpError {
    UmpError::HandlerFailed(format!("{provider} {detail}"))
}

fn response_json(response: reqwest::blocking::Response, provider: &str) -> Result<Value, UmpError> {
    if !response.status().is_success() {
        return Err(provider_failure(
            provider,
            &format!("request returned HTTP {}", response.status()),
        ));
    }
    let mut bytes = Vec::new();
    response
        .take(MAX_PROVIDER_RESPONSE_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| provider_failure(provider, "response could not be read"))?;
    if bytes.len() as u64 > MAX_PROVIDER_RESPONSE_BYTES {
        return Err(provider_failure(
            provider,
            "response exceeded the size limit",
        ));
    }
    serde_json::from_slice(&bytes).map_err(|_| provider_failure(provider, "returned invalid JSON"))
}

fn request_string<'a>(
    request: &'a Value,
    field: &str,
    provider: &str,
) -> Result<&'a str, UmpError> {
    request[field]
        .as_str()
        .filter(|value| !value.trim().is_empty())
        .ok_or_else(|| provider_failure(provider, &format!("request is missing {field}")))
}

fn model_name_segment(model: &str) -> Result<&str, UmpError> {
    let model = model.strip_prefix("models/").unwrap_or(model);
    if model.is_empty()
        || !model
            .chars()
            .all(|character| character.is_ascii_alphanumeric() || "._-".contains(character))
    {
        return Err(provider_failure("gemini", "model name is invalid"));
    }
    Ok(model)
}

fn token_count(value: &Value) -> Value {
    value.as_u64().map_or(Value::Null, |count| json!(count))
}

/// Joins every text part of a multi-part answer; `None` when it has no text.
fn joined_text(parts: &Value) -> Option<String> {
    let texts: Vec<&str> = parts
        .as_array()?
        .iter()
        .filter_map(|part| part["text"].as_str())
        .collect();
    (!texts.is_empty()).then(|| texts.concat())
}

/// Catalog entries for the models a local llama.cpp server reports in `/v1/models`.
/// Its runtime loads one model, named by `--alias`.
fn llamacpp_models(payload: &Value) -> Vec<Value> {
    payload["data"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|item| item["id"].as_str())
        .filter(|id| !id.is_empty() && id.len() <= 128 && !id.contains(char::is_whitespace))
        .map(|id| {
            json!({"id": format!("llamacpp/{id}"), "object": "model", "created": 0,
            "owned_by": "llamacpp", "source": "llamacpp", "name": id,
            "display_name": format!("{id} · llama.cpp local"), "base_model": id,
            "capability": "ai.chat.completions", "protocol": "UMP/0.1"})
        })
        .collect()
}

fn chat_response(provider: &str, payload: &Value, model: &str) -> Result<Value, UmpError> {
    let (content, finish_reason, prompt_tokens, completion_tokens) = match provider {
        "ollama" => (
            payload["message"]["content"].as_str().map(str::to_owned),
            payload["done_reason"].as_str(),
            token_count(&payload["prompt_eval_count"]),
            token_count(&payload["eval_count"]),
        ),
        "trainingmesh" | "openai" | "fermion" | "llamacpp" => (
            payload["choices"][0]["message"]["content"]
                .as_str()
                .map(str::to_owned),
            payload["choices"][0]["finish_reason"].as_str(),
            token_count(&payload["usage"]["prompt_tokens"]),
            token_count(&payload["usage"]["completion_tokens"]),
        ),
        "anthropic" => (
            joined_text(&payload["content"]),
            payload["stop_reason"].as_str(),
            token_count(&payload["usage"]["input_tokens"]),
            token_count(&payload["usage"]["output_tokens"]),
        ),
        "gemini" => (
            joined_text(&payload["candidates"][0]["content"]["parts"]),
            payload["candidates"][0]["finishReason"].as_str(),
            token_count(&payload["usageMetadata"]["promptTokenCount"]),
            token_count(&payload["usageMetadata"]["candidatesTokenCount"]),
        ),
        _ => return Err(provider_failure(provider, "is not supported")),
    };
    let content = content.ok_or_else(|| provider_failure(provider, "returned no text content"))?;
    Ok(json!({
        "content": content,
        "model": model,
        "provider": provider,
        "finish_reason": finish_reason,
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "available": !prompt_tokens.is_null() && !completion_tokens.is_null()
        }
    }))
}

/// Callers stop waiting for a catalog long before an inference would time out.
/// An optional service that answers its own capabilities through this gateway:
/// ToolAgent (finds, creates and runs tools) and Security Agent (infrastructure security).
#[derive(Clone)]
struct Delegate {
    name: &'static str,
    url: String,
    token: String,
    /// Names it owns. The first is its namespace, whose capabilities need no lookup.
    prefixes: &'static [&'static str],
}

impl Delegate {
    const TOOLS: &'static [&'static str] = &["toolagent.", "tool."];
    const SECURITY: &'static [&'static str] = &["security."];
    const FLOWMAP: &'static [&'static str] = &["flowmap."];
    const OBSERVABILITY: &'static [&'static str] = &["observability."];
    const WORKSPACE: &'static [&'static str] = &["workspace."];
    const VAULT: &'static [&'static str] = &["vault."];

    fn from_env(
        name: &'static str,
        token: &str,
        url: &str,
        default: &str,
        prefixes: &'static [&'static str],
    ) -> Option<Self> {
        let token = std::env::var(token).unwrap_or_default();
        let url = std::env::var(url).unwrap_or_else(|_| default.into());
        (!token.trim().is_empty()).then(|| Self {
            name,
            url: url.trim_end_matches('/').to_owned(),
            token: token.trim().to_owned(),
            prefixes,
        })
    }

    /// The services configured in this process.
    fn configured() -> Vec<Self> {
        [
            Self::from_env(
                "ToolAgent",
                "TOOLAGENT_TOKEN",
                "TOOLAGENT_BASE_URL",
                "http://toolagent:8080",
                Self::TOOLS,
            ),
            Self::from_env(
                "Security Agent",
                "SECURITY_AGENT_TOKEN",
                "SECURITY_AGENT_BASE_URL",
                "http://security-agent:8080",
                Self::SECURITY,
            ),
            Self::from_env(
                "Agent Flow Map",
                "AGENT_FLOW_MAP_TOKEN",
                "AGENT_FLOW_MAP_BASE_URL",
                "http://agent-flow-map:8080",
                Self::FLOWMAP,
            ),
            Self::from_env(
                "Observability Agents",
                "OBSERVABILITY_TOKEN",
                "OBSERVABILITY_BASE_URL",
                "http://observability-agents:8080",
                Self::OBSERVABILITY,
            ),
            Self::from_env(
                "AI Workspace",
                "WORKSPACE_UMP_TOKEN",
                "WORKSPACE_UMP_BASE_URL",
                "http://saas:8000",
                Self::WORKSPACE,
            ),
            Self::from_env(
                "Vault Agent",
                "VAULT_TOKEN",
                "VAULT_BASE_URL",
                "http://vault-agent:8080",
                Self::VAULT,
            ),
        ]
        .into_iter()
        .flatten()
        .collect()
    }

    #[cfg(test)]
    fn tool_agent_at(url: String, token: String) -> Self {
        Self {
            name: "ToolAgent",
            url,
            token,
            prefixes: Self::TOOLS,
        }
    }

    #[cfg(test)]
    fn security_agent_at(url: String, token: String) -> Self {
        Self {
            name: "Security Agent",
            url,
            token,
            prefixes: Self::SECURITY,
        }
    }

    #[cfg(test)]
    fn agent_flow_map_at(url: String, token: String) -> Self {
        Self {
            name: "Agent Flow Map",
            url,
            token,
            prefixes: Self::FLOWMAP,
        }
    }

    #[cfg(test)]
    fn observability_at(url: String, token: String) -> Self {
        Self {
            name: "Observability Agents",
            url,
            token,
            prefixes: Self::OBSERVABILITY,
        }
    }

    #[cfg(test)]
    fn workspace_at(url: String, token: String) -> Self {
        Self {
            name: "AI Workspace",
            url,
            token,
            prefixes: Self::WORKSPACE,
        }
    }

    #[cfg(test)]
    fn vault_at(url: String, token: String) -> Self {
        Self {
            name: "Vault Agent",
            url,
            token,
            prefixes: Self::VAULT,
        }
    }

    fn owns(&self, capability: &str) -> bool {
        self.prefixes
            .iter()
            .any(|prefix| capability.starts_with(prefix))
    }

    /// Only ToolAgent receives files, so only its requests may be large.
    fn accepts_files(&self) -> bool {
        self.prefixes == Self::TOOLS
    }

    /// What it offers now. Manifests outside its own names are ignored.
    fn manifests(&self) -> Result<Vec<Manifest>, UmpError> {
        let response = http_client()?
            .get(format!("{}/v1/capabilities", self.url))
            .bearer_auth(&self.token)
            .timeout(CATALOG_TIMEOUT)
            .send()
            .map_err(|_| provider_failure(self.name, "is unavailable"))?;
        let mut payload = response_json(response, self.name)?;
        let manifests: Vec<Manifest> = serde_json::from_value(payload["data"].take())
            .map_err(|_| provider_failure(self.name, "returned an invalid catalog"))?;
        Ok(manifests
            .into_iter()
            .filter(|manifest| self.owns(&manifest.capability))
            .collect())
    }

    /// Runs one capability as a one-task workflow and returns its artifact.
    fn call(&self, capability: &str, input: Value) -> Result<Value, UmpError> {
        let Value::Object(input) = input else {
            return Err(provider_failure(self.name, "input must be an object"));
        };
        let task = Task::new(
            "call",
            capability,
            input
                .into_iter()
                .map(|(name, value)| (name, InputValue::Literal(value))),
        );
        let response = http_client()?
            .post(format!("{}/v1/workflows/run", self.url))
            .bearer_auth(&self.token)
            .json(&json!({"tasks": [task]}))
            .send()
            .map_err(|_| provider_failure(self.name, "is unavailable"))?;
        let succeeded = response.status().is_success();
        let mut bytes = Vec::new();
        response
            .take(MAX_TOOL_BODY_BYTES as u64 + 1)
            .read_to_end(&mut bytes)
            .map_err(|_| provider_failure(self.name, "response could not be read"))?;
        if bytes.len() > MAX_TOOL_BODY_BYTES {
            return Err(provider_failure(
                self.name,
                "response exceeded the size limit",
            ));
        }
        let mut payload: Value = serde_json::from_slice(&bytes)
            .map_err(|_| provider_failure(self.name, "returned invalid JSON"))?;
        if !succeeded {
            let message = payload["error"]["message"]
                .as_str()
                .or_else(|| payload["error"].as_str())
                .unwrap_or("request failed");
            let message = message.strip_prefix("Handler failed: ").unwrap_or(message);
            return Err(provider_failure(
                &format!("{}:", self.name),
                &message.chars().take(500).collect::<String>(),
            ));
        }
        payload["completed"]["call"]
            .as_str()
            .map(str::to_owned)
            .and_then(|artifact| payload["artifacts"].get_mut(&artifact).map(Value::take))
            .ok_or_else(|| provider_failure(self.name, "returned no result"))
    }

    /// The manifest and handler of one of its capabilities, resolved when requested because
    /// ToolAgent's library grows while UMP runs.
    fn provision(&self, capability: &str) -> Option<(Manifest, Handler)> {
        let manifest = if capability.starts_with(self.prefixes[0]) {
            Manifest::new(
                capability,
                "0.1.0",
                capability,
                [("request", JsonType::Object)],
                [("response", JsonType::Object)],
            )
        } else {
            self.manifests()
                .inspect_err(|error| eprintln!("UMP {} discovery failed: {error}", self.name))
                .ok()?
                .into_iter()
                .find(|manifest| manifest.capability == capability)?
        };
        let (service, capability) = (self.clone(), capability.to_owned());
        let handler: Handler = Arc::new(move |input| service.call(&capability, input));
        Some((manifest, handler))
    }
}

/// Resolves each capability with the service that owns it.
fn provisioner(services: &[Delegate]) -> Option<Provisioner> {
    if services.is_empty() {
        return None;
    }
    let services = services.to_vec();
    Some(Arc::new(move |capability| {
        services
            .iter()
            .find(|service| service.owns(capability))?
            .provision(capability)
    }))
}

/// Memory reserved for a large request until it is answered.
struct LargeRequest(usize);

impl LargeRequest {
    fn reserve(bytes: usize) -> Option<Self> {
        LARGE_BYTES_IN_FLIGHT
            .try_update(Ordering::AcqRel, Ordering::Acquire, |used| {
                used.checked_add(bytes)
                    .filter(|total| *total <= MAX_LARGE_BYTES_IN_FLIGHT)
            })
            .ok()
            .map(|_| Self(bytes))
    }
}

impl Drop for LargeRequest {
    fn drop(&mut self) {
        LARGE_BYTES_IN_FLIGHT.fetch_sub(self.0, Ordering::AcqRel);
    }
}

const CATALOG_TIMEOUT: Duration = Duration::from_secs(10);

/// Entry of Training Mesh's catalog, completed with how the ecosystem reaches the model.
fn trained_model(entry: &Value) -> Value {
    let mut model = entry.clone();
    if let Some(object) = model.as_object_mut() {
        for (field, value) in [
            ("owned_by", "trainingmesh"),
            ("source", "trainingmesh"),
            ("protocol", "UMP/0.1"),
            ("capability", "trainingmesh.chat.completions"),
        ] {
            object.entry(field).or_insert_with(|| json!(value));
        }
    }
    model
}

fn provider_models(
    client: &reqwest::blocking::Client,
    provider: &str,
    api_key: &str,
    trainingmesh_url: &str,
    ollama_url: &str,
) -> Result<Value, UmpError> {
    let request = match provider {
        "trainingmesh" => client.get(format!("{trainingmesh_url}/v1/models")),
        "ollama" => client.get(format!("{ollama_url}/api/tags")),
        "openai" => client
            .get("https://api.openai.com/v1/models")
            .bearer_auth(api_key),
        "anthropic" => client
            .get("https://api.anthropic.com/v1/models")
            .header("x-api-key", api_key)
            .header("anthropic-version", "2023-06-01"),
        "gemini" => client
            .get("https://generativelanguage.googleapis.com/v1beta/models")
            .header("x-goog-api-key", api_key),
        _ => return Err(provider_failure(provider, "is not supported")),
    };
    let response = request
        .timeout(CATALOG_TIMEOUT)
        .send()
        .map_err(|_| provider_failure(provider, "model catalog is unavailable"))?;
    let payload = response_json(response, provider)?;
    let models = match provider {
        "ollama" => payload["models"].as_array().map(|entries| {
            entries
                .iter()
                .filter_map(|entry| entry["name"].as_str().map(str::to_owned))
                .collect::<Vec<_>>()
        }),
        "gemini" => payload["models"].as_array().map(|entries| {
            entries
                .iter()
                .filter_map(|entry| entry["name"].as_str())
                .map(|name| name.strip_prefix("models/").unwrap_or(name).to_owned())
                .collect::<Vec<_>>()
        }),
        "trainingmesh" | "openai" | "anthropic" => payload["data"].as_array().map(|entries| {
            entries
                .iter()
                .filter_map(|entry| entry["id"].as_str().map(str::to_owned))
                .collect::<Vec<_>>()
        }),
        _ => None,
    }
    .ok_or_else(|| provider_failure(provider, "returned an invalid model catalog"))?;
    // Only trained models have properties worth inheriting; the rest are just names.
    let details: Vec<Value> = match (provider, payload["data"].as_array()) {
        ("trainingmesh", Some(entries)) => entries.iter().map(trained_model).collect(),
        _ => Vec::new(),
    };
    Ok(json!({"models": models, "details": details}))
}

/// Splits system instructions from the turns, for providers that take them apart.
fn split_system(messages: &[Value]) -> (String, Vec<Value>) {
    let (system, turns): (Vec<&Value>, Vec<&Value>) = messages
        .iter()
        .partition(|message| message["role"] == "system");
    let system = system
        .iter()
        .filter_map(|message| message["content"].as_str())
        .collect::<Vec<_>>()
        .join("\n");
    (system, turns.into_iter().cloned().collect())
}

fn run_chat_completion(
    client: &reqwest::blocking::Client,
    request: &Value,
    trainingmesh_url: &str,
    ollama_url: &str,
    fermion_url: &str,
    fermion_key: &str,
    llamacpp_url: &str,
) -> Result<Value, UmpError> {
    let provider = request_string(request, "provider", "inference")?;
    let requested_model = request_string(request, "model", provider)?;
    let (provider, model) = if provider == "trainingmesh" {
        if let Some(model) = requested_model.strip_prefix("ollama/") {
            ("ollama", model)
        } else if requested_model == "fermion/neutrino-2" {
            ("fermion", "neutrino-2")
        } else if let Some(model) = requested_model.strip_prefix("llamacpp/") {
            ("llamacpp", model)
        } else {
            (provider, requested_model)
        }
    } else {
        (provider, requested_model)
    };
    let messages = request["messages"]
        .as_array()
        .ok_or_else(|| provider_failure(provider, "request is missing messages"))?;
    let api_key = request["api_key"].as_str().unwrap_or("");
    if !["ollama", "trainingmesh", "fermion", "llamacpp"].contains(&provider)
        && api_key.trim().is_empty()
    {
        return Err(provider_failure(provider, "API key is required"));
    }
    // Unset limits are omitted so each provider applies its own default.
    let max_tokens = request["max_tokens"].as_u64();
    if max_tokens.is_some_and(|value| !(1..=32768).contains(&value)) {
        return Err(provider_failure(
            provider,
            "max_tokens is outside the supported range",
        ));
    }
    let temperature = request["temperature"].as_f64();
    if temperature.is_some_and(|value| !(0.0..=2.0).contains(&value)) {
        return Err(provider_failure(
            provider,
            "temperature is outside the supported range",
        ));
    }
    let schema = request.get("schema").filter(|value| !value.is_null());
    let response = match provider {
        "ollama" => {
            let mut body = json!({
                "model": model,
                "messages": messages,
                "stream": false,
                "think": request["thinking_level"].as_str().map_or(json!(false), |level| json!(level)),
                "options": {}
            });
            if let Some(temperature) = temperature {
                body["options"]["temperature"] = json!(temperature);
            }
            if let Some(max_tokens) = max_tokens {
                body["options"]["num_predict"] = json!(max_tokens);
            }
            if let Some(context_tokens) = request["context_tokens"].as_u64() {
                body["options"]["num_ctx"] = json!(context_tokens);
            }
            if !request["keep_alive"].is_null() {
                body["keep_alive"] = request["keep_alive"].clone();
            }
            if let Some(schema) = schema {
                body["format"] = schema.clone();
            }
            client
                .post(format!("{ollama_url}/api/chat"))
                .json(&body)
                .send()
        }
        "trainingmesh" => {
            let mut body = json!({
                "model": model,
                "messages": messages,
                "stream": false
            });
            if let Some(temperature) = temperature {
                body["temperature"] = json!(temperature);
            }
            if let Some(max_tokens) = max_tokens {
                body["max_tokens"] = json!(max_tokens);
            }
            if let Some(schema) = schema {
                body["response_format"] = json!({
                    "type": "json_schema",
                    "json_schema": {
                        "name": "structured_output",
                        "strict": request["schema_strict"].as_bool().unwrap_or(false),
                        "schema": schema
                    }
                });
            }
            client
                .post(format!("{trainingmesh_url}/v1/chat/completions"))
                .json(&body)
                .send()
        }
        "fermion" => {
            if model != "neutrino-2" || fermion_key.is_empty() {
                return Err(provider_failure("fermion", "model or internal key is unavailable"));
            }
            let mut body = json!({"model": model, "messages": messages, "stream": false,
                "reasoning_effort": "none"});
            if let Some(temperature) = temperature { body["temperature"] = json!(temperature); }
            if let Some(max_tokens) = max_tokens { body["max_tokens"] = json!(max_tokens); }
            if let Some(schema) = schema { body["response_format"] = json!({"type":"json_schema", "json_schema": schema}); }
            client.post(format!("{fermion_url}/v1/chat/completions"))
                .bearer_auth(fermion_key).json(&body).send()
        }
        "llamacpp" => {
            // Thinking is off unless asked for: on CPU it can take minutes.
            let mut body = json!({"model": model, "messages": messages, "stream": false,
                "chat_template_kwargs": {"enable_thinking": request["thinking_level"].is_string()}});
            if let Some(temperature) = temperature { body["temperature"] = json!(temperature); }
            if let Some(max_tokens) = max_tokens { body["max_tokens"] = json!(max_tokens); }
            if let Some(schema) = schema {
                body["response_format"] = json!({"type": "json_schema",
                    "json_schema": {"name": "structured_output", "schema": schema}});
            }
            client.post(format!("{llamacpp_url}/v1/chat/completions")).json(&body).send()
        }
        "openai" => {
            let mut body = json!({
                "model": model,
                "messages": messages,
                "store": false
            });
            if let Some(temperature) = temperature {
                body["temperature"] = json!(temperature);
            }
            if let Some(max_tokens) = max_tokens {
                body["max_completion_tokens"] = json!(max_tokens);
            }
            if let Some(schema) = schema {
                body["response_format"] = json!({
                    "type": "json_schema",
                    "json_schema": {
                        "name": "structured_output",
                        "strict": request["schema_strict"].as_bool().unwrap_or(false),
                        "schema": schema
                    }
                });
            }
            client
                .post("https://api.openai.com/v1/chat/completions")
                .bearer_auth(api_key)
                .json(&body)
                .send()
        }
        "anthropic" => {
            let (system, turns) = split_system(messages);
            let mut body = json!({
                "model": model,
                "system": system,
                "messages": turns,
                // Anthropic requires an explicit limit.
                "max_tokens": max_tokens.unwrap_or(4096)
            });
            if let Some(temperature) = temperature {
                body["temperature"] = json!(temperature);
            }
            if let Some(schema) = schema {
                body["output_config"] = json!({
                    "format": {"type": "json_schema", "schema": schema}
                });
            }
            client
                .post("https://api.anthropic.com/v1/messages")
                .header("x-api-key", api_key)
                .header("anthropic-version", "2023-06-01")
                .json(&body)
                .send()
        }
        "gemini" => {
            let model = model_name_segment(model)?;
            let (system, turns) = split_system(messages);
            let contents = turns
                .iter()
                .map(|value| {
                    json!({
                        "role": if value["role"] == "assistant" { "model" } else { "user" },
                        "parts": [{"text": value["content"]}]
                    })
                })
                .collect::<Vec<_>>();
            let mut generation = json!({});
            if let Some(temperature) = temperature {
                generation["temperature"] = json!(temperature);
            }
            if let Some(max_tokens) = max_tokens {
                generation["maxOutputTokens"] = json!(max_tokens);
            }
            if let Some(schema) = schema {
                generation["responseMimeType"] = json!("application/json");
                generation["responseJsonSchema"] = schema.clone();
            }
            if let Some(level) = request["thinking_level"].as_str() {
                if !["low", "medium", "high"].contains(&level) {
                    return Err(provider_failure("gemini", "thinking level is invalid"));
                }
                generation["thinkingConfig"] = json!({"thinkingLevel": level});
            }
            let mut body = json!({"contents": contents, "generationConfig": generation});
            if !system.is_empty() {
                body["systemInstruction"] = json!({"parts":[{"text":system}]});
            }
            client
                .post(format!(
                    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                ))
                .header("x-goog-api-key", api_key)
                .json(&body)
                .send()
        }
        _ => return Err(provider_failure(provider, "is not supported")),
    }
    .map_err(|_| provider_failure(provider, "inference is unavailable"))?;
    let payload = response_json(response, provider)?;
    chat_response(provider, &payload, model)
}

/// Counts one `ai.chat.completions` call under the provider and model that answered it, or the
/// ones requested when it failed.
fn record_model_call(request: &Value, response: Option<&Value>, elapsed: Duration) {
    let requested = (
        request["provider"].as_str().unwrap_or("unknown"),
        request["model"].as_str().unwrap_or("unknown"),
    );
    match response {
        Some(reply) => metrics::model(
            reply["provider"].as_str().unwrap_or(requested.0),
            reply["model"].as_str().unwrap_or(requested.1),
            true,
            elapsed,
            reply["usage"]["prompt_tokens"].as_u64(),
            reply["usage"]["completion_tokens"].as_u64(),
        ),
        None => metrics::model(requested.0, requested.1, false, elapsed, None, None),
    }
}

#[derive(Deserialize)]
struct WorkflowRequest {
    tasks: Vec<Task>,
}

fn runtime(services: &[Delegate]) -> Result<Runtime, UmpError> {
    let mut runtime = Runtime::new(provisioner(services));
    let normalize = Manifest::new(
        "ump.reference.normalize",
        "0.1.0",
        "text.normalize",
        [("text", JsonType::String)],
        [("text", JsonType::String)],
    );
    let normalize_handler: Handler = Arc::new(|input| {
        let text = input["text"]
            .as_str()
            .ok_or_else(|| UmpError::HandlerFailed("text must be a string".into()))?;
        Ok(json!({"text": text.split_whitespace().collect::<Vec<_>>().join(" ")}))
    });
    runtime.register(normalize, normalize_handler)?;

    let count = Manifest::new(
        "ump.reference.word_count",
        "0.1.0",
        "text.count_words",
        [("text", JsonType::String)],
        [("words", JsonType::Number)],
    );
    let count_handler: Handler = Arc::new(|input| {
        let text = input["text"]
            .as_str()
            .ok_or_else(|| UmpError::HandlerFailed("text must be a string".into()))?;
        Ok(json!({"words": text.split_whitespace().count()}))
    });
    runtime.register(count, count_handler)?;

    let base_url = std::env::var("TRAINING_MESH_BASE_URL")
        .unwrap_or_else(|_| "http://mesh-inference:18000".into())
        .trim_end_matches('/')
        .to_owned();
    let ollama_url = std::env::var("OLLAMA_BASE_URL")
        .unwrap_or_else(|_| "http://mesh-ollama:11434".into())
        .trim_end_matches('/')
        .to_owned();
    let fermion_url = std::env::var("FERMION_BASE_URL")
        .unwrap_or_else(|_| "http://mesh-fermion:8000".into())
        .trim_end_matches('/')
        .to_owned();
    let fermion_key = std::env::var("FERMION_API_KEY").unwrap_or_default();
    let llamacpp_url = std::env::var("LLAMACPP_BASE_URL")
        .unwrap_or_else(|_| "http://mesh-llamacpp:8080".into())
        .trim_end_matches('/')
        .to_owned();
    let client = http_client()?;

    let models = Manifest::new(
        "trainingmesh.model_catalog",
        "0.1.0",
        "trainingmesh.models.list",
        std::iter::empty::<(String, JsonType)>(),
        [("models", JsonType::Array)],
    );
    let models_client = client.clone();
    let models_base_url = base_url.clone();
    let models_ollama_url = ollama_url.clone();
    let models_fermion_url = fermion_url.clone();
    let models_fermion_key = fermion_key.clone();
    let models_llamacpp_url = llamacpp_url.clone();
    let models_handler: Handler = Arc::new(move |_| {
        let mut models = Vec::new();
        if let Ok(response) = models_client
            .get(format!("{models_base_url}/v1/models"))
            .timeout(CATALOG_TIMEOUT)
            .send()
        {
            if response.status().is_success() {
                if let Ok(payload) = response.json::<Value>() {
                    if let Some(published) = payload["data"].as_array() {
                        models.extend(published.iter().map(trained_model));
                    }
                }
            }
        }
        if let Ok(response) = models_client
            .get(format!("{models_ollama_url}/api/tags"))
            .timeout(CATALOG_TIMEOUT)
            .send()
        {
            if response.status().is_success() {
                if let Ok(payload) = response.json::<Value>() {
                    if let Some(ollama_models) = payload["models"].as_array() {
                        let mut available = ollama_models
                            .iter()
                            .filter_map(|model| model["name"].as_str())
                            .map(|name| {
                                json!({
                                    "id": format!("ollama/{name}"),
                                    "object": "model",
                                    "created": 0,
                                    "owned_by": "ecosystem",
                                    "display_name": name
                                })
                            })
                            .collect::<Vec<_>>();
                        available.sort_by(|a, b| a["id"].as_str().cmp(&b["id"].as_str()));
                        models.splice(0..0, available);
                    }
                }
            }
        }
        if !models_fermion_key.is_empty() {
            if let Ok(response) = models_client
                .get(format!("{models_fermion_url}/v1/models"))
                .bearer_auth(&models_fermion_key)
                .timeout(Duration::from_secs(3))
                .send()
            {
                if response.status().is_success() {
                    if let Ok(payload) = response.json::<Value>() {
                        if payload["data"].as_array().is_some_and(|items| {
                            items.iter().any(|item| item["id"] == "neutrino-2")
                        }) {
                            models.push(json!({"id":"fermion/neutrino-2", "object":"model",
                                "created":0, "owned_by":"fermion", "source":"fermion",
                                "name":"Neutrino-2", "display_name":"Neutrino-2 · Fermion Research",
                                "base_model":"neutrino-2", "capability":"ai.chat.completions",
                                "protocol":"UMP/0.1", "training_mode":"rag",
                                "attribution":"Powered by Neutrino, Fermion Research"}));
                        }
                    }
                }
            }
        }
        if let Ok(response) = models_client
            .get(format!("{models_llamacpp_url}/v1/models"))
            .timeout(Duration::from_secs(3))
            .send()
        {
            if response.status().is_success() {
                if let Ok(payload) = response.json::<Value>() {
                    models.extend(llamacpp_models(&payload));
                }
            }
        }
        if models.is_empty() {
            return Err(UmpError::HandlerFailed(
                "No ecosystem model catalog is available".into(),
            ));
        }
        Ok(json!({"models": models}))
    });
    runtime.register(models, models_handler)?;

    let provider_catalog = Manifest::new(
        "ump.ai.model_catalog",
        "0.1.0",
        "ai.models.list",
        [("request", JsonType::Object)],
        [("models", JsonType::Array), ("details", JsonType::Array)],
    );
    let provider_models_client = client.clone();
    let provider_models_trainingmesh_url = base_url.clone();
    let provider_models_ollama_url = ollama_url.clone();
    let provider_models_handler: Handler = Arc::new(move |input| {
        let request = &input["request"];
        let provider = request_string(request, "provider", "model catalog")?;
        let api_key = request["api_key"].as_str().unwrap_or("");
        if !["ollama", "trainingmesh"].contains(&provider) && api_key.trim().is_empty() {
            return Err(provider_failure(provider, "API key is required"));
        }
        provider_models(
            &provider_models_client,
            provider,
            api_key,
            &provider_models_trainingmesh_url,
            &provider_models_ollama_url,
        )
    });
    runtime.register(provider_catalog, provider_models_handler)?;

    let provider_chat = Manifest::new(
        "ump.ai.model_inference",
        "0.1.0",
        "ai.chat.completions",
        [("request", JsonType::Object)],
        [("response", JsonType::Object)],
    );
    let provider_chat_client = client.clone();
    let provider_chat_trainingmesh_url = base_url.clone();
    let provider_chat_ollama_url = ollama_url.clone();
    let provider_chat_fermion_url = fermion_url.clone();
    let provider_chat_fermion_key = fermion_key.clone();
    let provider_chat_llamacpp_url = llamacpp_url.clone();
    let provider_chat_handler: Handler = Arc::new(move |input| {
        let started = Instant::now();
        let result = run_chat_completion(
            &provider_chat_client,
            &input["request"],
            &provider_chat_trainingmesh_url,
            &provider_chat_ollama_url,
            &provider_chat_fermion_url,
            &provider_chat_fermion_key,
            &provider_chat_llamacpp_url,
        );
        record_model_call(&input["request"], result.as_ref().ok(), started.elapsed());
        Ok(json!({"response": result?}))
    });
    runtime.register(provider_chat, provider_chat_handler)?;

    let chat = Manifest::new(
        "trainingmesh.model_inference",
        "0.1.0",
        "trainingmesh.chat.completions",
        [
            ("model", JsonType::String),
            ("messages", JsonType::Array),
            ("max_tokens", JsonType::Number),
            ("temperature", JsonType::Number),
        ],
        [("content", JsonType::String), ("model", JsonType::String)],
    );
    let chat_client = client;
    let chat_ollama_url = ollama_url;
    let chat_handler: Handler = Arc::new(move |input| {
        let model = input["model"]
            .as_str()
            .ok_or_else(|| UmpError::HandlerFailed("model is required".into()))?;
        let messages = input["messages"]
            .as_array()
            .ok_or_else(|| UmpError::HandlerFailed("messages are required".into()))?;
        let max_tokens = input["max_tokens"]
            .as_u64()
            .ok_or_else(|| UmpError::HandlerFailed("max_tokens must be an integer".into()))?;
        let temperature = input["temperature"]
            .as_f64()
            .ok_or_else(|| UmpError::HandlerFailed("temperature must be numeric".into()))?;
        let (response, is_ollama) = if let Some(ollama_model) = model.strip_prefix("ollama/") {
            (
                chat_client
                    .post(format!("{chat_ollama_url}/api/chat"))
                    .json(&json!({
                        "model": ollama_model,
                        "messages": messages,
                        "stream": false,
                        "think": false,
                        "options": {
                            "num_predict": max_tokens,
                            "temperature": temperature
                        }
                    }))
                    .send(),
                true,
            )
        } else {
            (
                chat_client
                    .post(format!("{base_url}/v1/chat/completions"))
                    .json(&json!({
                        "model": model,
                        "messages": messages,
                        "max_tokens": max_tokens,
                        "temperature": temperature,
                        "stream": false
                    }))
                    .send(),
                false,
            )
        };
        let response = response.map_err(|_| {
            UmpError::HandlerFailed("Ecosystem model inference is unavailable".into())
        })?;
        if !response.status().is_success() {
            return Err(UmpError::HandlerFailed(format!(
                "Training Mesh inference returned HTTP {}",
                response.status()
            )));
        }
        let payload: Value = response
            .json()
            .map_err(|_| UmpError::HandlerFailed("Training Mesh response is invalid".into()))?;
        let content = if is_ollama {
            payload["message"]["content"].as_str()
        } else {
            payload["choices"][0]["message"]["content"].as_str()
        }
        .ok_or_else(|| UmpError::HandlerFailed("Training Mesh returned no content".into()))?;
        Ok(json!({"content": content, "model": model}))
    });
    runtime.register(chat, chat_handler)?;
    Ok(runtime)
}

fn run_training_mesh_catalog() -> Result<Value, UmpError> {
    let mut runtime = runtime(&[])?;
    let completed = runtime.run(&[Task::new(
        "catalog",
        "trainingmesh.models.list",
        std::iter::empty::<(String, InputValue)>(),
    )])?;
    let artifact_id = &completed["catalog"];
    let models = runtime.artifacts[artifact_id]
        .get("models")
        .cloned()
        .ok_or_else(|| UmpError::HandlerFailed("Training Mesh model catalog is invalid".into()))?;
    Ok(models)
}

fn response(status: &'static str, body: Value) -> (u16, &'static str, Vec<u8>) {
    let code = status.parse::<u16>().unwrap_or(500);
    let body = serde_json::to_vec(&body).unwrap_or_else(|_| b"{}".to_vec());
    (code, status, body)
}

fn route(
    method: &str,
    path: &str,
    body: &[u8],
    services: &[Delegate],
) -> (u16, &'static str, Vec<u8>) {
    match (method, path) {
        ("GET", "/health") => response(
            "200 OK",
            json!({"status":"ok", "protocol":"UMP", "protocol_version":"0.1", "runtime":"rust"}),
        ),
        ("GET", "/v1/protocol") => response(
            "200 OK",
            json!({"name":"UMP", "version":"0.1", "status":"experimental", "transport_binding":transport_binding()}),
        ),
        ("GET", "/v1/capabilities") => {
            // These manifests expose only trusted local fixtures and the
            // Training Mesh adapters owned by this UMP runtime.
            let mut manifests = vec![
                Manifest::new(
                    "ump.reference.normalize",
                    "0.1.0",
                    "text.normalize",
                    [("text", JsonType::String)],
                    [("text", JsonType::String)],
                ),
                Manifest::new(
                    "ump.reference.word_count",
                    "0.1.0",
                    "text.count_words",
                    [("text", JsonType::String)],
                    [("words", JsonType::Number)],
                ),
                Manifest::new(
                    "trainingmesh.model_catalog",
                    "0.1.0",
                    "trainingmesh.models.list",
                    std::iter::empty::<(String, JsonType)>(),
                    [("models", JsonType::Array)],
                ),
                Manifest::new(
                    "trainingmesh.model_inference",
                    "0.1.0",
                    "trainingmesh.chat.completions",
                    [
                        ("model", JsonType::String),
                        ("messages", JsonType::Array),
                        ("max_tokens", JsonType::Number),
                        ("temperature", JsonType::Number),
                    ],
                    [("content", JsonType::String), ("model", JsonType::String)],
                ),
                Manifest::new(
                    "ump.ai.model_catalog",
                    "0.1.0",
                    "ai.models.list",
                    [("request", JsonType::Object)],
                    [("models", JsonType::Array)],
                ),
                Manifest::new(
                    "ump.ai.model_inference",
                    "0.1.0",
                    "ai.chat.completions",
                    [("request", JsonType::Object)],
                    [("response", JsonType::Object)],
                ),
            ];
            // Without ToolAgent or Security Agent the rest of the catalog is still valid.
            for service in services {
                match service.manifests() {
                    Ok(offered) => manifests.extend(offered),
                    Err(error) => eprintln!("UMP {} discovery failed: {error}", service.name),
                }
            }
            response("200 OK", json!({"data":manifests}))
        }
        ("GET", "/v1/metrics") => response("200 OK", metrics::snapshot()),
        ("GET", "/v1/models") => match run_training_mesh_catalog() {
            Ok(models) => response("200 OK", json!({"object":"list", "data":models})),
            Err(error) => response(
                "503 Service Unavailable",
                json!({"error":{"message":error.to_string()}}),
            ),
        },
        ("POST", "/v1/workflows/run") => {
            let request: WorkflowRequest = match serde_json::from_slice(body) {
                Ok(request) => request,
                Err(error) => {
                    return response(
                        "400 Bad Request",
                        json!({"error":"invalid_json", "detail":error.to_string()}),
                    )
                }
            };
            if body.len() > MAX_BODY_BYTES
                && !request.tasks.iter().all(|task| {
                    services
                        .iter()
                        .any(|service| service.accepts_files() && service.owns(&task.capability))
                })
            {
                return too_large();
            }
            let mut runtime = match runtime(services) {
                Ok(runtime) => runtime,
                Err(error) => {
                    return response(
                        "500 Internal Server Error",
                        json!({"error":error.to_string()}),
                    )
                }
            };
            let started = Instant::now();
            let outcome = runtime.run(&request.tasks);
            let elapsed = started.elapsed();
            for task in &request.tasks {
                metrics::capability(&task.capability, outcome.is_ok(), elapsed);
            }
            match outcome {
                Ok(completed) => response(
                    "200 OK",
                    json!({
                        "completed": completed,
                        "artifacts": runtime.artifacts,
                        "events": runtime.events,
                    }),
                ),
                Err(error @ UmpError::HandlerFailed(_)) => response(
                    "502 Bad Gateway",
                    json!({"error":{"message":error.to_string()}}),
                ),
                Err(error) => response(
                    "422 Unprocessable Content",
                    json!({"error":error.to_string()}),
                ),
            }
        }
        ("GET", "/") => response(
            "200 OK",
            json!({
                "service":"UMP Rust reference runtime",
                "endpoints":["GET /health", "GET /metrics", "GET /v1/protocol", "GET /v1/capabilities", "GET /v1/metrics", "GET /v1/models", "POST /v1/workflows/run", "GET /v1/events", "POST /v1/events"]
            }),
        ),
        _ => response("404 Not Found", json!({"error":"not_found"})),
    }
}

fn too_large() -> (u16, &'static str, Vec<u8>) {
    response(
        "413 Content Too Large",
        json!({"error":"request_body_too_large"}),
    )
}

/// How UMP is reached: plain HTTP only when no certificate is configured (tests and the demo).
fn transport_binding() -> &'static str {
    if tls::Files::from_env().is_some() {
        "HTTP/1.1 JSON over TLS 1.3 with mutual authentication"
    } else {
        "HTTP/1.1 JSON"
    }
}

/// Serves one request. `caller` is the common name of the client certificate when the connection
/// is mutually authenticated.
fn handle_connection<S: Read + Write>(stream: &mut S, caller: Option<&str>) -> io::Result<()> {
    let mut reader = BufReader::new(&mut *stream);
    let mut request_line = String::new();
    reader.read_line(&mut request_line)?;
    let mut parts = request_line.split_whitespace();
    let method = parts.next().unwrap_or("").to_owned();
    let target = parts.next().unwrap_or("");
    let (path, query) = target.split_once('?').unwrap_or((target, ""));
    let (path, query) = (path.to_owned(), query.to_owned());
    let mut content_length = 0usize;
    let mut line = String::new();
    loop {
        line.clear();
        if reader.read_line(&mut line)? == 0 || line == "\r\n" || line == "\n" {
            break;
        }
        if let Some((name, value)) = line.split_once(':') {
            if name.eq_ignore_ascii_case("content-length") {
                content_length = value.trim().parse().unwrap_or(usize::MAX);
            }
        }
    }
    let services = Delegate::configured();
    let limit = if path == "/v1/events" {
        events::MAX_BODY_BYTES
    } else if services.iter().any(Delegate::accepts_files) && path == "/v1/workflows/run" {
        MAX_TOOL_BODY_BYTES
    } else {
        MAX_BODY_BYTES
    };
    if content_length > limit {
        drop(reader);
        let (_, status, body) = too_large();
        return write_response(stream, status, body);
    }
    let _reserved = if content_length > MAX_BODY_BYTES {
        let Some(reserved) = LargeRequest::reserve(content_length) else {
            drop(reader);
            let (_, status, body) = response(
                "503 Service Unavailable",
                json!({"error":{"message":"Too many large requests; try again shortly"}}),
            );
            return write_response(stream, status, body);
        };
        Some(reserved)
    } else {
        None
    };
    let mut body = vec![0; content_length];
    reader.read_exact(&mut body)?;
    drop(reader);
    if method == "GET" && path == "/metrics" {
        metrics::http("/metrics", 200);
        return write_typed(
            stream,
            "200 OK",
            "text/plain; version=0.0.4; charset=utf-8",
            metrics::prometheus().into_bytes(),
        );
    }
    let (code, status, body) = if path == "/v1/events" {
        events_route(&method, &query, &body, caller)
    } else {
        route(&method, &path, &body, &services)
    };
    metrics::http(route_label(&path), code);
    write_response(stream, status, body)
}

/// `POST /v1/events` publishes a process event; `GET /v1/events?user=&owner=&limit=` lists the
/// ones a user may see.
fn events_route(
    method: &str,
    query: &str,
    body: &[u8],
    caller: Option<&str>,
) -> (u16, &'static str, Vec<u8>) {
    let store = events::Store::global();
    match method {
        "POST" => match store.publish(body, caller) {
            Ok(event) => response("200 OK", event),
            Err(message) => response(
                "422 Unprocessable Content",
                json!({"error":{"message":message}}),
            ),
        },
        "GET" => {
            let (user, owner, limit) = events::query(query);
            response("200 OK", store.list(&user, owner, limit))
        }
        _ => response(
            "405 Method Not Allowed",
            json!({"error":"method_not_allowed"}),
        ),
    }
}

/// The route a path belongs to, so request counters do not grow with arbitrary paths.
fn route_label(path: &str) -> &'static str {
    match path {
        "/" => "/",
        "/health" => "/health",
        "/v1/protocol" => "/v1/protocol",
        "/v1/capabilities" => "/v1/capabilities",
        "/v1/models" => "/v1/models",
        "/v1/metrics" => "/v1/metrics",
        "/v1/workflows/run" => "/v1/workflows/run",
        "/v1/events" => "/v1/events",
        _ => "other",
    }
}

fn write_response(stream: &mut impl Write, status: &str, body: Vec<u8>) -> io::Result<()> {
    write_typed(stream, status, "application/json; charset=utf-8", body)
}

fn write_typed(
    stream: &mut impl Write,
    status: &str,
    content_type: &str,
    body: Vec<u8>,
) -> io::Result<()> {
    let mut reply = format!(
        "HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nConnection: close\r\nX-Content-Type-Options: nosniff\r\n\r\n",
        body.len()
    )
    .into_bytes();
    reply.extend(body);
    stream.write_all(&reply)?;
    stream.flush()
}

/// Handshakes, identifies the caller by its certificate and serves the request over TLS.
fn serve_tls(stream: TcpStream, config: Arc<rustls::ServerConfig>) -> io::Result<()> {
    let connection = rustls::ServerConnection::new(config).map_err(io::Error::other)?;
    let mut tls = rustls::StreamOwned::new(connection, stream);
    while tls.conn.is_handshaking() {
        tls.conn.complete_io(&mut tls.sock)?;
    }
    let caller = tls
        .conn
        .peer_certificates()
        .and_then(|chain| chain.first())
        .and_then(|cert| tls::common_name(cert));
    handle_connection(&mut tls, caller.as_deref())?;
    tls.conn.send_close_notify();
    tls.conn.complete_io(&mut tls.sock).map(|_| ())
}

fn serve(mut stream: TcpStream, tls: Option<Arc<rustls::ServerConfig>>) -> io::Result<()> {
    stream.set_read_timeout(Some(Duration::from_secs(15)))?;
    stream.set_write_timeout(Some(Duration::from_secs(15)))?;
    match tls {
        Some(config) => serve_tls(stream, config),
        None => handle_connection(&mut stream, None),
    }
}

fn main() -> io::Result<()> {
    let address = std::env::var("UMP_BIND_ADDRESS").unwrap_or_else(|_| "0.0.0.0:8080".into());
    let tls = tls::Files::from_env()
        .map(|files| tls::server_config(&files))
        .transpose()?;
    let listener = TcpListener::bind(&address)?;
    eprintln!(
        "UMP Rust reference runtime listening on {address} ({})",
        transport_binding()
    );
    for connection in listener.incoming() {
        match connection {
            Ok(stream) => {
                let tls = tls.clone();
                let started = std::thread::Builder::new().spawn(move || {
                    if let Err(error) = serve(stream, tls) {
                        eprintln!("UMP HTTP request failed: {error}");
                    }
                });
                if let Err(error) = started {
                    eprintln!("UMP request dropped: {error}");
                }
            }
            Err(error) => eprintln!("UMP accept failed: {error}"),
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Serves one canned JSON response and returns the request body it received.
    fn upstream(reply: Value) -> (String, std::thread::JoinHandle<(String, Value)>) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}", listener.local_addr().unwrap());
        let handle = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut reader = BufReader::new(stream.try_clone().unwrap());
            let mut request_line = String::new();
            reader.read_line(&mut request_line).unwrap();
            let mut length = 0usize;
            loop {
                let mut line = String::new();
                reader.read_line(&mut line).unwrap();
                if line == "\r\n" {
                    break;
                }
                if let Some((name, value)) = line.split_once(':') {
                    if name.eq_ignore_ascii_case("content-length") {
                        length = value.trim().parse().unwrap();
                    }
                }
            }
            let mut body = vec![0; length];
            reader.read_exact(&mut body).unwrap();
            write_response(&mut stream, "200 OK", serde_json::to_vec(&reply).unwrap()).unwrap();
            let path = request_line.split_whitespace().nth(1).unwrap().to_owned();
            (path, serde_json::from_slice(&body).unwrap_or(Value::Null))
        });
        (url, handle)
    }

    #[test]
    fn ollama_inference_keeps_schema_and_reports_usage() {
        let (url, server) = upstream(json!({
            "message": {"content": "{}"}, "done_reason": "stop",
            "prompt_eval_count": 7, "eval_count": 3
        }));
        let result = run_chat_completion(
            &http_client().unwrap(),
            &json!({"provider":"trainingmesh","model":"ollama/qwen3:8b",
                "messages":[{"role":"user","content":"hola"}],
                "max_tokens":64,"temperature":0.2,"schema":{"type":"object"}}),
            "http://127.0.0.1:1",
            &url,
            "http://127.0.0.1:1",
            "",
            "http://127.0.0.1:1",
        )
        .unwrap();
        let (path, body) = server.join().unwrap();
        assert_eq!(path, "/api/chat");
        assert_eq!(body["model"], "qwen3:8b");
        assert_eq!(body["format"], json!({"type":"object"}));
        assert_eq!(result["usage"]["prompt_tokens"], 7);
        assert_eq!(result["finish_reason"], "stop");
    }

    #[test]
    fn ollama_receives_the_requested_thinking_level() {
        for (level, expected) in [(json!("low"), json!("low")), (Value::Null, json!(false))] {
            let (url, server) = upstream(json!({"message": {"content": "ok"}}));
            run_chat_completion(
                &http_client().unwrap(),
                &json!({"provider":"ollama","model":"gpt-oss:20b","thinking_level":level,
                    "messages":[{"role":"user","content":"hola"}]}),
                "http://127.0.0.1:1",
                &url,
                "http://127.0.0.1:1",
                "",
                "http://127.0.0.1:1",
            )
            .unwrap();
            assert_eq!(server.join().unwrap().1["think"], expected);
        }
    }

    #[test]
    fn trained_models_are_listed_with_the_properties_other_services_inherit() {
        let (url, server) = upstream(json!({"data":[
            {"id":"trainingmesh-zeus","version":"v2","loss":1.5,"owned_by":"trainingmesh"}
        ]}));
        let listed = provider_models(
            &http_client().unwrap(),
            "trainingmesh",
            "",
            &url,
            "http://127.0.0.1:1",
        )
        .unwrap();
        assert_eq!(server.join().unwrap().0, "/v1/models");
        assert_eq!(listed["models"], json!(["trainingmesh-zeus"]));
        assert_eq!(listed["details"][0]["version"], "v2");
        assert_eq!(
            listed["details"][0]["capability"],
            "trainingmesh.chat.completions"
        );

        // Not answering is different from having nothing published.
        let down = provider_models(
            &http_client().unwrap(),
            "trainingmesh",
            "",
            "http://127.0.0.1:1",
            "",
        );
        assert!(down.is_err());

        let (url, server) = upstream(json!({"models":[{"name":"qwen3:8b"}]}));
        let listed = provider_models(
            &http_client().unwrap(),
            "ollama",
            "",
            "http://127.0.0.1:1",
            &url,
        )
        .unwrap();
        server.join().unwrap();
        assert_eq!(listed, json!({"models":["qwen3:8b"],"details":[]}));
    }

    #[test]
    fn trained_model_is_sent_to_training_mesh() {
        let (url, server) = upstream(json!({
            "choices":[{"message":{"content":"respuesta"},"finish_reason":"stop"}]
        }));
        let result = run_chat_completion(
            &http_client().unwrap(),
            &json!({"provider":"trainingmesh","model":"trainingmesh-zeus",
                "messages":[{"role":"user","content":"hola"}],"max_tokens":160}),
            &url,
            "http://127.0.0.1:1",
            "http://127.0.0.1:1",
            "",
            "http://127.0.0.1:1",
        )
        .unwrap();
        let (path, body) = server.join().unwrap();
        assert_eq!(path, "/v1/chat/completions");
        assert_eq!(body["model"], "trainingmesh-zeus");
        assert_eq!(body["max_tokens"], 160);
        assert_eq!(result["content"], "respuesta");
    }

    #[test]
    fn neutrino_is_routed_through_ump_with_canonical_model_id() {
        let (url, server) = upstream(json!({
            "choices":[{"message":{"content":"respuesta"},"finish_reason":"stop"}],
            "usage":{"prompt_tokens":4,"completion_tokens":2}
        }));
        let result = run_chat_completion(
            &http_client().unwrap(),
            &json!({"provider":"trainingmesh","model":"fermion/neutrino-2",
                "messages":[{"role":"user","content":"hola"}],"max_tokens":64}),
            "http://127.0.0.1:1",
            "http://127.0.0.1:1",
            &url,
            "test-key",
            "http://127.0.0.1:1",
        )
        .unwrap();
        let (path, body) = server.join().unwrap();
        assert_eq!(path, "/v1/chat/completions");
        assert_eq!(body["model"], "neutrino-2");
        assert_eq!(body["reasoning_effort"], "none");
        assert_eq!(result["content"], "respuesta");
        assert_eq!(result["usage"]["prompt_tokens"], 4);
    }

    #[test]
    fn llamacpp_models_are_routed_through_ump_without_thinking() {
        let (url, server) = upstream(json!({
            "choices":[{"message":{"content":"hola"},"finish_reason":"stop"}],
            "usage":{"prompt_tokens":3,"completion_tokens":1}
        }));
        let result = run_chat_completion(
            &http_client().unwrap(),
            &json!({"provider":"trainingmesh","model":"llamacpp/Qwen4-35B-A3B",
                "messages":[{"role":"user","content":"hola"}],"max_tokens":32}),
            "http://127.0.0.1:1",
            "http://127.0.0.1:1",
            "http://127.0.0.1:1",
            "",
            &url,
        )
        .unwrap();
        let (path, body) = server.join().unwrap();
        assert_eq!(path, "/v1/chat/completions");
        assert_eq!(body["model"], "Qwen4-35B-A3B");
        assert_eq!(body["chat_template_kwargs"]["enable_thinking"], false);
        assert_eq!(body["max_tokens"], 32);
        assert_eq!(
            (result["provider"].as_str(), result["content"].as_str()),
            (Some("llamacpp"), Some("hola"))
        );
    }

    #[test]
    fn llamacpp_catalog_names_its_models_canonically() {
        let models =
            llamacpp_models(&json!({"data":[{"id":"Qwen4-35B-A3B"},{"id":"bad id"},{"id":""}]}));
        assert_eq!(models.len(), 1);
        assert_eq!(models[0]["id"], "llamacpp/Qwen4-35B-A3B");
        assert_eq!(models[0]["owned_by"], "llamacpp");
        assert!(llamacpp_models(&json!({"error":"loading"})).is_empty());
    }

    #[test]
    fn unset_generation_limits_are_left_to_the_provider() {
        let (url, server) = upstream(json!({"choices":[{"message":{"content":"ok"}}]}));
        run_chat_completion(
            &http_client().unwrap(),
            &json!({"provider":"trainingmesh","model":"m","temperature":null,
                "messages":[{"role":"user","content":"hola"}]}),
            &url,
            "http://127.0.0.1:1",
            "http://127.0.0.1:1",
            "",
            "http://127.0.0.1:1",
        )
        .unwrap();
        let (_, body) = server.join().unwrap();
        assert!(body.get("temperature").is_none());
        assert!(body.get("max_tokens").is_none());
    }

    #[test]
    fn multipart_answers_are_joined_instead_of_truncated() {
        let anthropic =
            json!({"content":[{"type":"text","text":"uno "},{"type":"text","text":"dos"}]});
        let gemini = json!({"candidates":[{"content":{"parts":[{"text":"uno "},{"text":"dos"}]}}]});
        assert_eq!(
            chat_response("anthropic", &anthropic, "m").unwrap()["content"],
            "uno dos"
        );
        assert_eq!(
            chat_response("gemini", &gemini, "m").unwrap()["content"],
            "uno dos"
        );
        assert!(chat_response("gemini", &json!({"candidates":[]}), "m").is_err());
    }

    #[test]
    fn every_system_message_is_separated_from_the_conversation() {
        let messages = [
            json!({"role":"system","content":"a"}),
            json!({"role":"user","content":"hola"}),
            json!({"role":"system","content":"b"}),
        ];
        let (system, turns) = split_system(&messages);
        assert_eq!(system, "a\nb");
        assert_eq!(turns, vec![json!({"role":"user","content":"hola"})]);
    }

    #[test]
    fn cloud_inference_without_a_key_fails_without_echoing_the_request() {
        let body = json!({"tasks":[{"id":"t","capability":"ai.chat.completions","inputs":{
            "request":{"kind":"literal","value":{"provider":"openai","model":"m","api_key":" ",
                "messages":[{"role":"user","content":"dato-privado"}]}}}}]});
        let (_, status, reply) = route(
            "POST",
            "/v1/workflows/run",
            body.to_string().as_bytes(),
            &[],
        );
        let reply = String::from_utf8(reply).unwrap();
        assert_eq!(status, "502 Bad Gateway");
        assert!(reply.contains("API key is required"));
        assert!(!reply.contains("dato-privado"));
    }

    fn tool_agent(url: String) -> Vec<Delegate> {
        vec![Delegate::tool_agent_at(url, "test-token".into())]
    }

    fn workflow(capability: &str, inputs: Value) -> Vec<u8> {
        json!({"tasks":[{"id":"t","capability":capability,"inputs":inputs}]})
            .to_string()
            .into_bytes()
    }

    #[test]
    fn tool_tasks_are_forwarded_to_toolagent() {
        let (url, server) = upstream(json!({
            "completed":{"call":"a1"},
            "artifacts":{"a1":{"response":{"task_id":"abc","status":"running"}}}
        }));
        let body = workflow(
            "toolagent.tasks.solve",
            json!({"request":{"kind":"literal","value":{"goal":"suma"}}}),
        );
        let (_, status, reply) = route("POST", "/v1/workflows/run", &body, &tool_agent(url));
        let reply: Value = serde_json::from_slice(&reply).unwrap();
        assert_eq!(status, "200 OK", "{reply}");
        let artifact = reply["completed"]["t"].as_str().unwrap();
        assert_eq!(reply["artifacts"][artifact]["response"]["task_id"], "abc");
        let (path, sent) = server.join().unwrap();
        assert_eq!(path, "/v1/workflows/run");
        assert_eq!(sent["tasks"][0]["capability"], "toolagent.tasks.solve");
        assert_eq!(
            sent["tasks"][0]["inputs"]["request"]["value"]["goal"],
            "suma"
        );
    }

    #[test]
    fn security_tasks_are_forwarded_to_security_agent() {
        let (url, server) = upstream(json!({
            "completed":{"call":"a1"},
            "artifacts":{"a1":{"response":{"findings":[{"severity":"high"}]}}}
        }));
        let body = workflow(
            "security.findings.list",
            json!({"request":{"kind":"literal","value":{"tenant":"w1"}}}),
        );
        let services = [Delegate::security_agent_at(url, "security-token".into())];
        let (_, status, reply) = route("POST", "/v1/workflows/run", &body, &services);
        let reply: Value = serde_json::from_slice(&reply).unwrap();
        assert_eq!(status, "200 OK", "{reply}");
        let artifact = reply["completed"]["t"].as_str().unwrap();
        assert_eq!(
            reply["artifacts"][artifact]["response"]["findings"][0]["severity"],
            "high"
        );
        let (path, sent) = server.join().unwrap();
        assert_eq!(path, "/v1/workflows/run");
        assert_eq!(sent["tasks"][0]["capability"], "security.findings.list");
        // Each service only answers its own names, and a down Security Agent is reported.
        let services = [Delegate::security_agent_at(
            "http://127.0.0.1:1".into(),
            "t".into(),
        )];
        let tool = workflow(
            "toolagent.tasks.get",
            json!({"request":{"kind":"literal","value":{}}}),
        );
        assert_eq!(
            route("POST", "/v1/workflows/run", &tool, &services).1,
            "422 Unprocessable Content"
        );
        let (_, status, reply) = route("POST", "/v1/workflows/run", &body, &services);
        assert_eq!(status, "502 Bad Gateway");
        assert!(String::from_utf8(reply)
            .unwrap()
            .contains("Security Agent is unavailable"));
        assert_eq!(route("GET", "/v1/capabilities", b"", &services).1, "200 OK");
    }

    #[test]
    fn flow_map_tasks_are_forwarded_to_agent_flow_map_only() {
        let (url, server) = upstream(json!({
            "completed":{"call":"a1"},
            "artifacts":{"a1":{"response":{"run_id":"r1","status":"queued"}}}
        }));
        let body = workflow(
            "flowmap.runs.execute",
            json!({"request":{"kind":"literal","value":{"tenant":"w1","flow_id":"f1"}}}),
        );
        let services = [
            Delegate::security_agent_at("http://127.0.0.1:1".into(), "s".into()),
            Delegate::agent_flow_map_at(url, "flow-token".into()),
        ];
        let (_, status, reply) = route("POST", "/v1/workflows/run", &body, &services);
        let reply: Value = serde_json::from_slice(&reply).unwrap();
        assert_eq!(status, "200 OK", "{reply}");
        let artifact = reply["completed"]["t"].as_str().unwrap();
        assert_eq!(reply["artifacts"][artifact]["response"]["status"], "queued");
        let (path, sent) = server.join().unwrap();
        assert_eq!(path, "/v1/workflows/run");
        assert_eq!(sent["tasks"][0]["capability"], "flowmap.runs.execute");
        // Without Agent Flow Map its names do not exist, even with other services configured.
        let others = [Delegate::security_agent_at(
            "http://127.0.0.1:1".into(),
            "s".into(),
        )];
        assert_eq!(
            route("POST", "/v1/workflows/run", &body, &others).1,
            "422 Unprocessable Content"
        );
    }

    #[test]
    fn observability_workspace_and_vault_tasks_reach_only_their_owner() {
        for (capability, owner) in [
            ("observability.summary", "observability"),
            ("workspace.observability.snapshot", "workspace"),
            ("vault.stats", "vault"),
        ] {
            let (url, server) = upstream(json!({
                "completed":{"call":"a1"},
                "artifacts":{"a1":{"response":{"ok":true}}}
            }));
            let body = workflow(capability, json!({"request":{"kind":"literal","value":{}}}));
            let target = match owner {
                "observability" => Delegate::observability_at(url, "o".into()),
                "vault" => Delegate::vault_at(url, "v".into()),
                _ => Delegate::workspace_at(url, "w".into()),
            };
            let services = [
                Delegate::agent_flow_map_at("http://127.0.0.1:1".into(), "f".into()),
                target,
            ];
            let (_, status, reply) = route("POST", "/v1/workflows/run", &body, &services);
            assert_eq!(status, "200 OK", "{}", String::from_utf8_lossy(&reply));
            let (path, sent) = server.join().unwrap();
            assert_eq!(path, "/v1/workflows/run");
            assert_eq!(sent["tasks"][0]["capability"], capability);
            let others = [Delegate::agent_flow_map_at(
                "http://127.0.0.1:1".into(),
                "f".into(),
            )];
            assert_eq!(
                route("POST", "/v1/workflows/run", &body, &others).1,
                "422 Unprocessable Content"
            );
        }
    }

    #[test]
    fn workflow_calls_are_counted_in_the_metrics() {
        let body = workflow(
            "text.count_words",
            json!({"text":{"kind":"literal","value":"uno dos"}}),
        );
        assert_eq!(route("POST", "/v1/workflows/run", &body, &[]).1, "200 OK");
        let (_, status, reply) = route("GET", "/v1/metrics", b"", &[]);
        assert_eq!(status, "200 OK");
        let reply: Value = serde_json::from_slice(&reply).unwrap();
        assert!(
            reply["capabilities"]["text.count_words"]["calls"]
                .as_u64()
                .unwrap()
                >= 1
        );
        assert_eq!(route_label("/v1/metrics"), "/v1/metrics");
        assert_eq!(route_label("/../../etc"), "other");
    }

    #[test]
    fn without_toolagent_its_capabilities_do_not_exist() {
        let body = workflow(
            "toolagent.tasks.solve",
            json!({"request":{"kind":"literal","value":{}}}),
        );
        assert_eq!(
            route("POST", "/v1/workflows/run", &body, &[]).1,
            "422 Unprocessable Content"
        );
    }

    #[test]
    fn the_catalog_only_accepts_names_that_belong_to_toolagent() {
        let manifest = |capability: &str| {
            Manifest::new(
                capability,
                "0.1.0",
                capability,
                [("request", JsonType::Object)],
                [("response", JsonType::Object)],
            )
        };
        let (url, server) = upstream(json!({"data":[
            manifest("toolagent.tasks.solve"), manifest("tool.text.edit"), manifest("ai.chat.completions")
        ]}));
        let (_, _, reply) = route("GET", "/v1/capabilities", b"", &tool_agent(url));
        server.join().unwrap();
        let reply: Value = serde_json::from_slice(&reply).unwrap();
        let names: Vec<_> = reply["data"]
            .as_array()
            .unwrap()
            .iter()
            .map(|manifest| manifest["capability"].as_str().unwrap())
            .collect();
        assert!(names.contains(&"toolagent.tasks.solve") && names.contains(&"tool.text.edit"));
        assert_eq!(
            names
                .iter()
                .filter(|name| **name == "ai.chat.completions")
                .count(),
            1
        );
    }

    #[test]
    fn an_unreachable_toolagent_is_reported_and_does_not_break_the_catalog() {
        let tools = || tool_agent("http://127.0.0.1:1".into());
        assert_eq!(route("GET", "/v1/capabilities", b"", &tools()).1, "200 OK");
        let body = workflow(
            "toolagent.tasks.get",
            json!({"request":{"kind":"literal","value":{"task_id":"x"}}}),
        );
        let (_, status, reply) = route("POST", "/v1/workflows/run", &body, &tools());
        let reply = String::from_utf8(reply).unwrap();
        assert_eq!(status, "502 Bad Gateway");
        assert!(reply.contains("ToolAgent is unavailable"));
        assert!(!reply.contains("test-token"));
    }

    #[test]
    fn only_tool_tasks_may_carry_large_bodies() {
        let text = "x".repeat(MAX_BODY_BYTES + 1);
        let body = workflow(
            "text.normalize",
            json!({"text":{"kind":"literal","value":text}}),
        );
        let tools = tool_agent("http://127.0.0.1:1".into());
        assert_eq!(
            route("POST", "/v1/workflows/run", &body, &tools).1,
            "413 Content Too Large"
        );
        let body = workflow(
            "toolagent.tasks.solve",
            json!({"request":{"kind":"literal","value":{"goal":text}}}),
        );
        assert_eq!(
            route("POST", "/v1/workflows/run", &body, &tools).1,
            "502 Bad Gateway"
        );
    }

    #[test]
    fn large_requests_share_a_fixed_amount_of_memory() {
        let first = LargeRequest::reserve(MAX_TOOL_BODY_BYTES).unwrap();
        let _second = LargeRequest::reserve(MAX_TOOL_BODY_BYTES).unwrap();
        assert!(LargeRequest::reserve(1).is_none());
        drop(first);
        assert!(LargeRequest::reserve(1).is_some());
    }

    fn fixture(name: &str) -> String {
        format!("{}/tests/fixtures/{name}", env!("CARGO_MANIFEST_DIR"))
    }

    fn files(cert: &str, key: &str) -> tls::Files {
        tls::Files {
            cert: fixture(cert),
            key: fixture(key),
            ca: fixture("ca.pem"),
            client_auth: tls::ClientAuth::Required,
        }
    }

    #[test]
    fn the_core_speaks_only_mutually_authenticated_tls() {
        let config = tls::server_config(&files("server.pem", "server.key")).unwrap();
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!(
            "https://localhost:{}",
            listener.local_addr().unwrap().port()
        );
        std::thread::spawn(move || {
            for stream in listener.incoming().flatten() {
                let config = config.clone();
                std::thread::spawn(move || serve(stream, Some(config)));
            }
        });
        let client = |cert: Option<(&str, &str)>| {
            let builder = reqwest::blocking::Client::builder().timeout(Duration::from_secs(5));
            match cert {
                Some((cert, key)) => tls::client(builder, &files(cert, key)).unwrap(),
                None => builder.tls_certs_merge([reqwest::Certificate::from_pem(
                    &std::fs::read(fixture("ca.pem")).unwrap(),
                )
                .unwrap()]),
            }
            .build()
            .unwrap()
        };

        let trusted = client(Some(("client.pem", "client.key")));
        let health = trusted.get(format!("{url}/health")).send().unwrap();
        assert_eq!(health.status(), 200);

        // The certificate, not the body, says who publishes.
        let event = json!({"id":"tls-1","service":"vault","title":"Escaneo","state":"running","audience":{"all":true}});
        let published: Value = trusted
            .post(format!("{url}/v1/events"))
            .json(&event)
            .send()
            .unwrap()
            .json()
            .unwrap();
        assert_eq!(published["service"], "security-agent");
        let listed: Value = trusted
            .get(format!("{url}/v1/events?user=u1"))
            .send()
            .unwrap()
            .json()
            .unwrap();
        assert!(listed["events"]
            .as_array()
            .unwrap()
            .iter()
            .any(|e| e["id"] == "tls-1"));

        assert!(
            client(None).get(format!("{url}/health")).send().is_err(),
            "no client certificate"
        );
        assert!(
            client(Some(("intruder.pem", "intruder.key")))
                .get(format!("{url}/health"))
                .send()
                .is_err(),
            "certificate from another CA"
        );
        let plain = format!(
            "http://127.0.0.1:{}/health",
            url.rsplit(':').next().unwrap()
        );
        assert!(client(None).get(plain).send().is_err(), "plain HTTP");
    }
}
