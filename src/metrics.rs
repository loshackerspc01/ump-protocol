//! Counters of what the gateway served since it started: workflow calls per capability and
//! model calls with the tokens each provider reported. Exposed in Prometheus text format
//! (`GET /metrics`) and as JSON (`GET /v1/metrics`). Counters only grow; readers compute rates
//! and detect restarts when a counter goes down. They hold names, never prompts or keys.
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

/// Distinct names kept per family, so a caller inventing names cannot grow memory without bound.
const MAX_KEYS: usize = 512;

#[derive(Default, Clone)]
struct Calls {
    total: u64,
    failed: u64,
    millis: u64,
    max_millis: u64,
}

impl Calls {
    fn add(&mut self, ok: bool, elapsed: Duration) {
        let millis = u64::try_from(elapsed.as_millis()).unwrap_or(u64::MAX);
        self.total += 1;
        self.failed += u64::from(!ok);
        self.millis = self.millis.saturating_add(millis);
        self.max_millis = self.max_millis.max(millis);
    }

    fn json(&self) -> Value {
        json!({"calls": self.total, "failed": self.failed, "millis": self.millis, "max_millis": self.max_millis})
    }
}

#[derive(Default, Clone)]
struct ModelUse {
    calls: Calls,
    prompt_tokens: u64,
    completion_tokens: u64,
}

#[derive(Default)]
struct Registry {
    started: u64,
    capabilities: BTreeMap<String, Calls>,
    /// Keyed by (provider, model).
    models: BTreeMap<(String, String), ModelUse>,
    http: BTreeMap<(String, u16), u64>,
}

fn registry() -> &'static Mutex<Registry> {
    static REGISTRY: OnceLock<Mutex<Registry>> = OnceLock::new();
    REGISTRY.get_or_init(|| {
        Mutex::new(Registry {
            started: now(),
            ..Registry::default()
        })
    })
}

fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |d| d.as_secs())
}

fn with<T>(f: impl FnOnce(&mut Registry) -> T) -> T {
    let mut guard = registry().lock().unwrap_or_else(|e| e.into_inner());
    f(&mut guard)
}

/// Keeps a name printable and short; unknown or abusive names fold into `other`.
fn label(value: &str) -> String {
    let clean = !value.is_empty()
        && value.len() <= 128
        && value
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || "._-:/@".contains(c));
    if clean {
        value.to_owned()
    } else {
        "other".to_owned()
    }
}

fn entry<K: Ord + Clone, V: Default>(map: &mut BTreeMap<K, V>, key: K, other: K) -> &mut V {
    let key = if map.len() >= MAX_KEYS && !map.contains_key(&key) {
        other
    } else {
        key
    };
    map.entry(key).or_default()
}

/// One task of a workflow, with its outcome.
pub fn capability(name: &str, ok: bool, elapsed: Duration) {
    with(|r| entry(&mut r.capabilities, label(name), "other".into()).add(ok, elapsed));
}

/// One model call; tokens are those the provider reported (absent ones count as zero).
pub fn model(
    provider: &str,
    model: &str,
    ok: bool,
    elapsed: Duration,
    prompt_tokens: Option<u64>,
    completion_tokens: Option<u64>,
) {
    with(|r| {
        let key = (label(provider), label(model));
        let other = ("other".to_owned(), "other".to_owned());
        let usage = entry(&mut r.models, key, other);
        usage.calls.add(ok, elapsed);
        usage.prompt_tokens += prompt_tokens.unwrap_or(0);
        usage.completion_tokens += completion_tokens.unwrap_or(0);
    });
}

/// One HTTP request, by route template and status code.
pub fn http(route: &str, status: u16) {
    with(|r| {
        *entry(
            &mut r.http,
            (label(route), status),
            ("other".into(), status),
        ) += 1
    });
}

/// Every counter as JSON.
pub fn snapshot() -> Value {
    with(|r| {
        let capabilities: serde_json::Map<String, Value> = r
            .capabilities
            .iter()
            .map(|(name, calls)| (name.clone(), calls.json()))
            .collect();
        let models: Vec<Value> = r
            .models
            .iter()
            .map(|((provider, model), usage)| {
                let mut row = usage.calls.json();
                row["provider"] = json!(provider);
                row["model"] = json!(model);
                row["prompt_tokens"] = json!(usage.prompt_tokens);
                row["completion_tokens"] = json!(usage.completion_tokens);
                row
            })
            .collect();
        let http: Vec<Value> = r
            .http
            .iter()
            .map(|((route, status), count)| json!({"route": route, "status": status, "count": count}))
            .collect();
        json!({
            "started": r.started,
            "now": now(),
            "capabilities": capabilities,
            "models": models,
            "http": http,
        })
    })
}

fn escape(value: &str) -> String {
    value
        .replace('\\', "\\\\")
        .replace('"', "\\\"")
        .replace('\n', "\\n")
}

/// One counter family of the exposition: metric name, help text and how to read it.
type Family<T> = (&'static str, &'static str, fn(&T) -> u64);

/// Prometheus text exposition format 0.0.4.
pub fn prometheus() -> String {
    use std::fmt::Write;
    with(|r| {
        let mut out = String::with_capacity(4096);
        let _ = writeln!(out, "# HELP ump_start_time_seconds Unix time when the gateway started.\n# TYPE ump_start_time_seconds gauge\nump_start_time_seconds {}", r.started);
        let families: [Family<Calls>; 3] = [
            (
                "ump_capability_calls_total",
                "Workflow tasks run, by capability.",
                |c| c.total,
            ),
            (
                "ump_capability_failures_total",
                "Workflow tasks that failed, by capability.",
                |c| c.failed,
            ),
            (
                "ump_capability_duration_milliseconds_total",
                "Time spent in workflow tasks, by capability.",
                |c| c.millis,
            ),
        ];
        for (name, help, value) in families {
            let _ = writeln!(out, "# HELP {name} {help}\n# TYPE {name} counter");
            for (capability, calls) in &r.capabilities {
                let _ = writeln!(
                    out,
                    "{name}{{capability=\"{}\"}} {}",
                    escape(capability),
                    value(calls)
                );
            }
        }
        let families: [Family<ModelUse>; 5] = [
            (
                "ump_model_calls_total",
                "Model calls, by provider and model.",
                |m| m.calls.total,
            ),
            (
                "ump_model_failures_total",
                "Model calls that failed.",
                |m| m.calls.failed,
            ),
            (
                "ump_model_duration_milliseconds_total",
                "Time spent waiting for models.",
                |m| m.calls.millis,
            ),
            (
                "ump_model_prompt_tokens_total",
                "Prompt tokens reported by providers.",
                |m| m.prompt_tokens,
            ),
            (
                "ump_model_completion_tokens_total",
                "Completion tokens reported by providers.",
                |m| m.completion_tokens,
            ),
        ];
        for (name, help, value) in families {
            let _ = writeln!(out, "# HELP {name} {help}\n# TYPE {name} counter");
            for ((provider, model), usage) in &r.models {
                let _ = writeln!(
                    out,
                    "{name}{{provider=\"{}\",model=\"{}\"}} {}",
                    escape(provider),
                    escape(model),
                    value(usage)
                );
            }
        }
        let _ = writeln!(out, "# HELP ump_http_requests_total HTTP requests, by route and status.\n# TYPE ump_http_requests_total counter");
        for ((route, status), count) in &r.http {
            let _ = writeln!(
                out,
                "ump_http_requests_total{{route=\"{}\",status=\"{status}\"}} {count}",
                escape(route)
            );
        }
        out
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn counts_tokens_and_failures_and_exports_both_formats() {
        model(
            "ollama",
            "qwen3:4b-test",
            true,
            Duration::from_millis(40),
            Some(12),
            Some(5),
        );
        model(
            "ollama",
            "qwen3:4b-test",
            false,
            Duration::from_millis(10),
            None,
            None,
        );
        capability("ai.chat.completions.test", true, Duration::from_millis(50));
        http("/v1/test", 200);
        let json = snapshot();
        let row = json["models"]
            .as_array()
            .unwrap()
            .iter()
            .find(|row| row["model"] == "qwen3:4b-test")
            .unwrap()
            .clone();
        assert_eq!(row["calls"], 2);
        assert_eq!(row["failed"], 1);
        assert_eq!(row["prompt_tokens"], 12);
        assert_eq!(row["completion_tokens"], 5);
        assert_eq!(row["max_millis"], 40);
        let text = prometheus();
        assert!(text.contains(
            "ump_model_prompt_tokens_total{provider=\"ollama\",model=\"qwen3:4b-test\"} 12"
        ));
        assert!(text.contains("# TYPE ump_capability_calls_total counter"));
    }

    #[test]
    fn hostile_names_fold_into_other() {
        assert_eq!(label("bad name\n"), "other");
        assert_eq!(label(&"x".repeat(200)), "other");
        assert_eq!(label("ollama/qwen3:8b"), "ollama/qwen3:8b");
    }
}
