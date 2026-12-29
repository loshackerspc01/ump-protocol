use serde::Deserialize;
use serde_json::{json, Value};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::Arc;
use std::time::Duration;
use ump_protocol::{Handler, JsonType, Manifest, Runtime, Task, UmpError};

const MAX_BODY_BYTES: usize = 1_048_576;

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
    Ok(runtime)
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
            // The reference HTTP binding exposes only these trusted fixtures.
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
            ];
            response("200 OK", json!({"data":manifests}))
        }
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
                "endpoints":["GET /health", "GET /v1/protocol", "GET /v1/capabilities", "POST /v1/workflows/run"]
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
