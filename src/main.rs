use serde::Deserialize;
use serde_json::{json, Value};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::{Arc, OnceLock};
use std::time::Duration;
use ump_protocol::{Handler, InputValue, JsonType, Manifest, Runtime, Task, UmpError};

const MAX_BODY_BYTES: usize = 1_048_576;

static HTTP_CLIENT: OnceLock<reqwest::blocking::Client> = OnceLock::new();

fn http_client() -> Result<reqwest::blocking::Client, UmpError> {
    if let Some(client) = HTTP_CLIENT.get() {
        return Ok(client.clone());
    }
    let client = reqwest::blocking::Client::builder()
        .timeout(Duration::from_secs(120))
        .build()
        .map_err(|_| UmpError::HandlerFailed("HTTP client could not be initialized".into()))?;
    let _ = HTTP_CLIENT.set(client.clone());
    Ok(HTTP_CLIENT.get().cloned().unwrap_or(client))
}

#[derive(Deserialize)]
struct WorkflowRequest {
    tasks: Vec<Task>,
}

fn runtime() -> Result<Runtime, UmpError> {
    let mut runtime = Runtime::default();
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
    let models_handler: Handler = Arc::new(move |_| {
        let mut models = Vec::new();
        if let Ok(response) = models_client
            .get(format!("{models_base_url}/v1/models"))
            .send()
        {
            if response.status().is_success() {
                if let Ok(payload) = response.json::<Value>() {
                    if let Some(published) = payload["data"].as_array() {
                        models.extend(published.iter().cloned());
                    }
                }
            }
        }
        if let Ok(response) = models_client
            .get(format!("{models_ollama_url}/api/tags"))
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
        if models.is_empty() {
            return Err(UmpError::HandlerFailed(
                "No ecosystem model catalog is available".into(),
            ));
        }
        Ok(json!({"models": models}))
    });
    runtime.register(models, models_handler)?;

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
    let mut runtime = runtime()?;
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

fn route(method: &str, path: &str, body: &[u8]) -> (u16, &'static str, Vec<u8>) {
    match (method, path) {
        ("GET", "/health") => response(
            "200 OK",
            json!({"status":"ok", "protocol":"UMP", "protocol_version":"0.1", "runtime":"rust"}),
        ),
        ("GET", "/v1/protocol") => response(
            "200 OK",
            json!({"name":"UMP", "version":"0.1", "status":"experimental", "transport_binding":"HTTP/1.1 JSON"}),
        ),
        ("GET", "/v1/capabilities") => {
            // These manifests expose only trusted local fixtures and the
            // Training Mesh adapters owned by this UMP runtime.
            let manifests = [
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
            ];
            response("200 OK", json!({"data":manifests}))
        }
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
            let mut runtime = match runtime() {
                Ok(runtime) => runtime,
                Err(error) => {
                    return response(
                        "500 Internal Server Error",
                        json!({"error":error.to_string()}),
                    )
                }
            };
            match runtime.run(&request.tasks) {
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
                "endpoints":["GET /health", "GET /v1/protocol", "GET /v1/capabilities", "GET /v1/models", "POST /v1/workflows/run"]
            }),
        ),
        _ => response("404 Not Found", json!({"error":"not_found"})),
    }
}

fn handle_connection(stream: TcpStream) -> io::Result<()> {
    stream.set_read_timeout(Some(Duration::from_secs(15)))?;
    stream.set_write_timeout(Some(Duration::from_secs(15)))?;
    let mut reader = BufReader::new(stream.try_clone()?);
    let mut request_line = String::new();
    reader.read_line(&mut request_line)?;
    let mut parts = request_line.split_whitespace();
    let method = parts.next().unwrap_or("");
    let path = parts.next().unwrap_or("");
    let mut content_length = 0usize;
    let mut line = String::new();
    loop {
        line.clear();
        if reader.read_line(&mut line)? == 0 || line == "\r\n" || line == "\n" {
            break;
        }
        if let Some((name, value)) = line.split_once(':') {
            if name.eq_ignore_ascii_case("content-length") {
                content_length = value.trim().parse().unwrap_or(MAX_BODY_BYTES + 1);
            }
        }
    }
    if content_length > MAX_BODY_BYTES {
        let (_, status, body) = response(
            "413 Content Too Large",
            json!({"error":"request_body_too_large"}),
        );
        return write_response(stream, status, body);
    }
    let mut body = vec![0; content_length];
    reader.read_exact(&mut body)?;
    let (_, status, body) = route(method, path, &body);
    write_response(stream, status, body)
}

fn write_response(mut stream: TcpStream, status: &str, body: Vec<u8>) -> io::Result<()> {
    write!(
        stream,
        "HTTP/1.1 {status}\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\nX-Content-Type-Options: nosniff\r\n\r\n",
        body.len()
    )?;
    stream.write_all(&body)
}

fn main() -> io::Result<()> {
    let address = std::env::var("UMP_BIND_ADDRESS").unwrap_or_else(|_| "0.0.0.0:8080".into());
    let listener = TcpListener::bind(&address)?;
    eprintln!("UMP Rust reference runtime listening on {address}");
    for connection in listener.incoming() {
        match connection {
            Ok(stream) => {
                std::thread::spawn(move || {
                    if let Err(error) = handle_connection(stream) {
                        eprintln!("UMP HTTP request failed: {error}");
                    }
                });
            }
            Err(error) => eprintln!("UMP accept failed: {error}"),
        }
    }
    Ok(())
}
