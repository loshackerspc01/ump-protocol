//! Experimental, in-process UMP reference runtime.
//!
//! This crate validates and runs trusted Rust handlers. It is not a network
//! transport, sandbox, durable scheduler, or authorization system.

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fmt;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{SystemTime, UNIX_EPOCH};

static NEXT_ID: AtomicU64 = AtomicU64::new(1);

fn new_id() -> String {
    let timestamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos();
    format!(
        "ump-{timestamp}-{}",
        NEXT_ID.fetch_add(1, Ordering::Relaxed)
    )
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum UmpError {
    InvalidManifest(&'static str),
    DuplicateCapabilityOrIdentity,
    CapabilityUnavailable(String),
    WrongProvisionedCapability,
    InvalidWorkflow(&'static str),
    UnknownDependency,
    Cycle,
    InputFieldsMismatch,
    InvalidInputType(String),
    IncompatibleReference,
    InvalidOutput(String),
    HandlerFailed(String),
}

impl fmt::Display for UmpError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidManifest(message) => write!(f, "Invalid manifest: {message}"),
            Self::DuplicateCapabilityOrIdentity => {
                write!(f, "Duplicate capability or service identity")
            }
            Self::CapabilityUnavailable(capability) => {
                write!(f, "Capability unavailable: {capability}")
            }
            Self::WrongProvisionedCapability => write!(f, "Provisioned wrong capability"),
            Self::InvalidWorkflow(message) => write!(f, "Invalid workflow: {message}"),
            Self::UnknownDependency => write!(f, "Unknown dependency"),
            Self::Cycle => write!(f, "Workflow contains a cycle"),
            Self::InputFieldsMismatch => write!(f, "Task inputs do not match manifest"),
            Self::InvalidInputType(field) => write!(f, "Invalid input type for {field}"),
            Self::IncompatibleReference => write!(f, "Incompatible output reference"),
            Self::InvalidOutput(message) => write!(f, "Invalid output: {message}"),
            Self::HandlerFailed(message) => write!(f, "Handler failed: {message}"),
        }
    }
}

impl std::error::Error for UmpError {}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum JsonType {
    Null,
    Boolean,
    Number,
    String,
    Array,
    Object,
}

impl JsonType {
    fn matches(self, value: &Value) -> bool {
        match self {
            Self::Null => value.is_null(),
            Self::Boolean => value.is_boolean(),
            Self::Number => value.is_number(),
            Self::String => value.is_string(),
            Self::Array => value.is_array(),
            Self::Object => value.is_object(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Manifest {
    pub service_id: String,
    pub version: String,
    pub capability: String,
    pub inputs: BTreeMap<String, JsonType>,
    pub outputs: BTreeMap<String, JsonType>,
    #[serde(default)]
    pub permissions: Vec<String>,
}

impl Manifest {
    pub fn new(
        service_id: impl Into<String>,
        version: impl Into<String>,
        capability: impl Into<String>,
        inputs: impl IntoIterator<Item = (impl Into<String>, JsonType)>,
        outputs: impl IntoIterator<Item = (impl Into<String>, JsonType)>,
    ) -> Self {
        Self {
            service_id: service_id.into(),
            version: version.into(),
            capability: capability.into(),
            inputs: inputs.into_iter().map(|(k, v)| (k.into(), v)).collect(),
            outputs: outputs.into_iter().map(|(k, v)| (k.into(), v)).collect(),
            permissions: Vec::new(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Ref {
    pub task: String,
    pub field: String,
}

impl Ref {
    pub fn new(task: impl Into<String>, field: impl Into<String>) -> Self {
        Self {
            task: task.into(),
            field: field.into(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", content = "value", rename_all = "snake_case")]
pub enum InputValue {
    Literal(Value),
    Ref(Ref),
}

impl From<Value> for InputValue {
    fn from(value: Value) -> Self {
        Self::Literal(value)
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Task {
    pub id: String,
    pub capability: String,
    pub inputs: BTreeMap<String, InputValue>,
}

impl Task {
    pub fn new(
        id: impl Into<String>,
        capability: impl Into<String>,
        inputs: impl IntoIterator<Item = (impl Into<String>, InputValue)>,
    ) -> Self {
        Self {
            id: id.into(),
            capability: capability.into(),
            inputs: inputs.into_iter().map(|(k, v)| (k.into(), v)).collect(),
        }
    }
}

pub type Handler = Arc<dyn Fn(Value) -> Result<Value, UmpError> + Send + Sync>;
pub type Provisioner = Arc<dyn Fn(&str) -> Option<(Manifest, Handler)> + Send + Sync>;

#[derive(Clone)]
struct Service {
    manifest: Manifest,
    handler: Handler,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ResultEvent {
    pub protocol_version: String,
    pub event_id: String,
    pub event_type: String,
    pub workflow_id: String,
    pub task_id: String,
    pub service_id: String,
    pub service_version: String,
    pub artifact_id: String,
}

#[derive(Default)]
pub struct Runtime {
    services: BTreeMap<String, Service>,
    identities: BTreeSet<(String, String)>,
    provisioner: Option<Provisioner>,
    pub artifacts: BTreeMap<String, Map<String, Value>>,
    pub events: Vec<ResultEvent>,
}

impl Runtime {
    pub fn new(provisioner: Option<Provisioner>) -> Self {
        Self {
            provisioner,
            ..Self::default()
        }
    }

    pub fn register(&mut self, manifest: Manifest, handler: Handler) -> Result<(), UmpError> {
        if [
            manifest.service_id.as_str(),
            manifest.version.as_str(),
            manifest.capability.as_str(),
        ]
        .iter()
        .any(|value| value.trim().is_empty())
        {
            return Err(UmpError::InvalidManifest(
                "service, version and capability are required",
            ));
        }
        let identity = (manifest.service_id.clone(), manifest.version.clone());
        if self.services.contains_key(&manifest.capability) || self.identities.contains(&identity) {
            return Err(UmpError::DuplicateCapabilityOrIdentity);
        }
        self.identities.insert(identity);
        self.services
            .insert(manifest.capability.clone(), Service { manifest, handler });
        Ok(())
    }

    fn resolve(&mut self, capability: &str) -> Result<Service, UmpError> {
        if !self.services.contains_key(capability) {
            if let Some(provisioner) = self.provisioner.clone() {
                if let Some((manifest, handler)) = provisioner(capability) {
                    if manifest.capability != capability {
                        return Err(UmpError::WrongProvisionedCapability);
                    }
                    self.register(manifest, handler)?;
                }
            }
        }
        self.services
            .get(capability)
            .cloned()
            .ok_or_else(|| UmpError::CapabilityUnavailable(capability.to_owned()))
    }

    /// Validate the entire DAG, resolve pinned handlers and check all input
    /// schemas before invoking any handler.
    pub fn run(&mut self, tasks: &[Task]) -> Result<BTreeMap<String, String>, UmpError> {
        let mut by_id = BTreeMap::new();
        for task in tasks {
            if task.id.is_empty() || by_id.insert(task.id.as_str(), task).is_some() {
                return Err(UmpError::InvalidWorkflow(
                    "task IDs must be unique and nonempty",
                ));
            }
        }
        if tasks.is_empty() {
            return Err(UmpError::InvalidWorkflow("workflow must contain tasks"));
        }

        let mut dependencies: BTreeMap<&str, BTreeSet<&str>> = BTreeMap::new();
        for task in tasks {
            let deps = task
                .inputs
                .values()
                .filter_map(|input| match input {
                    InputValue::Ref(reference) => Some(reference.task.as_str()),
                    InputValue::Literal(_) => None,
                })
                .collect::<BTreeSet<_>>();
            if deps
                .iter()
                .any(|dependency| !by_id.contains_key(dependency))
            {
                return Err(UmpError::UnknownDependency);
            }
            dependencies.insert(task.id.as_str(), deps);
        }

        // Preserve task declaration order among equally-ready nodes.
        let mut order = Vec::with_capacity(tasks.len());
        while order.len() < tasks.len() {
            let next = tasks.iter().find(|task| {
                !order.contains(&task.id.as_str())
                    && dependencies[task.id.as_str()]
                        .iter()
                        .all(|dependency| order.contains(dependency))
            });
            match next {
                Some(task) => order.push(task.id.as_str()),
                None => return Err(UmpError::Cycle),
            }
        }

        let mut bindings = BTreeMap::new();
        for task_id in &order {
            let task = by_id[task_id];
            bindings.insert(*task_id, self.resolve(&task.capability)?);
        }
        for task_id in &order {
            let task = by_id[task_id];
            let service = &bindings[task_id];
            if task.inputs.keys().collect::<BTreeSet<_>>()
                != service.manifest.inputs.keys().collect::<BTreeSet<_>>()
            {
                return Err(UmpError::InputFieldsMismatch);
            }
            for (field, input) in &task.inputs {
                let expected = service.manifest.inputs[field];
                match input {
                    InputValue::Literal(value) if !expected.matches(value) => {
                        return Err(UmpError::InvalidInputType(field.clone()));
                    }
                    InputValue::Ref(reference) => {
                        let source = bindings
                            .get(reference.task.as_str())
                            .ok_or(UmpError::UnknownDependency)?;
                        if source.manifest.outputs.get(&reference.field) != Some(&expected) {
                            return Err(UmpError::IncompatibleReference);
                        }
                    }
                    InputValue::Literal(_) => {}
                }
            }
        }

        let workflow_id = new_id();
        let mut completed = BTreeMap::<String, String>::new();
        for task_id in order {
            let task = by_id[task_id];
            let service = &bindings[task_id];
            let mut data = Map::new();
            for (name, input) in &task.inputs {
                let value = match input {
                    InputValue::Literal(value) => value.clone(),
                    InputValue::Ref(reference) => {
                        let artifact_id = completed
                            .get(&reference.task)
                            .ok_or(UmpError::UnknownDependency)?;
                        self.artifacts
                            .get(artifact_id)
                            .and_then(|artifact| artifact.get(&reference.field))
                            .cloned()
                            .ok_or(UmpError::IncompatibleReference)?
                    }
                };
                data.insert(name.clone(), value);
            }
            let output = (service.handler)(Value::Object(data))
                .map_err(|error| UmpError::HandlerFailed(error.to_string()))?;
            let output = output
                .as_object()
                .ok_or_else(|| UmpError::InvalidOutput("result must be an object".into()))?;
            if output.len() != service.manifest.outputs.len()
                || service.manifest.outputs.iter().any(|(field, kind)| {
                    output
                        .get(field)
                        .map(|value| !kind.matches(value))
                        .unwrap_or(true)
                })
            {
                return Err(UmpError::InvalidOutput(
                    "fields or JSON types do not match manifest".into(),
                ));
            }
            let artifact_id = new_id();
            self.artifacts.insert(artifact_id.clone(), output.clone());
            self.events.push(ResultEvent {
                protocol_version: "0.1".into(),
                event_id: new_id(),
                event_type: "task.completed".into(),
                workflow_id: workflow_id.clone(),
                task_id: task_id.into(),
                service_id: service.manifest.service_id.clone(),
                service_version: service.manifest.version.clone(),
                artifact_id: artifact_id.clone(),
            });
            completed.insert(task_id.into(), artifact_id);
        }
        Ok(completed)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn handler(f: impl Fn(Value) -> Result<Value, UmpError> + Send + Sync + 'static) -> Handler {
        Arc::new(f)
    }

    fn manifest(
        service: &str,
        capability: &str,
        inputs: &[(&str, JsonType)],
        outputs: &[(&str, JsonType)],
    ) -> Manifest {
        Manifest::new(
            service,
            "1",
            capability,
            inputs.iter().map(|(k, v)| ((*k).to_owned(), *v)),
            outputs.iter().map(|(k, v)| ((*k).to_owned(), *v)),
        )
    }

    #[test]
    fn chain_and_reuse_provisions_once() {
        let provisions = Arc::new(AtomicU64::new(0));
        let provision_counter = provisions.clone();
        let provisioner: Provisioner = Arc::new(move |capability| {
            if capability != "count" {
                return None;
            }
            provision_counter.fetch_add(1, Ordering::Relaxed);
            Some((
                manifest(
                    "counter",
                    "count",
                    &[("text", JsonType::String)],
                    &[("n", JsonType::Number)],
                ),
                handler(|data| Ok(serde_json::json!({"n": data["text"].as_str().unwrap().len()}))),
            ))
        });
        let mut runtime = Runtime::new(Some(provisioner));
        runtime
            .register(
                manifest(
                    "normalizer",
                    "norm",
                    &[("text", JsonType::String)],
                    &[("text", JsonType::String)],
                ),
                handler(|data| {
                    Ok(serde_json::json!({"text": data["text"].as_str().unwrap().trim()}))
                }),
            )
            .unwrap();
        let tasks = vec![
            Task::new(
                "b",
                "count",
                [("text", InputValue::Ref(Ref::new("a", "text")))],
            ),
            Task::new(
                "a",
                "norm",
                [("text", InputValue::Literal(serde_json::json!(" hi ")))],
            ),
        ];
        for _ in 0..2 {
            let completed = runtime.run(&tasks).unwrap();
            assert_eq!(runtime.artifacts[&completed["b"]]["n"], 2);
        }
        assert_eq!(provisions.load(Ordering::Relaxed), 1);
        assert_eq!(runtime.events.len(), 4);
        assert_eq!(runtime.events[0].workflow_id, runtime.events[1].workflow_id);
        assert_ne!(runtime.events[0].workflow_id, runtime.events[2].workflow_id);
    }

    #[test]
    fn rejects_cycles_before_handlers_run() {
        let calls = Arc::new(AtomicU64::new(0));
        let counted = calls.clone();
        let mut runtime = Runtime::default();
        runtime
            .register(
                manifest(
                    "normalizer",
                    "norm",
                    &[("text", JsonType::String)],
                    &[("text", JsonType::String)],
                ),
                handler(move |data| {
                    counted.fetch_add(1, Ordering::Relaxed);
                    Ok(data)
                }),
            )
            .unwrap();
        let tasks = vec![Task::new(
            "a",
            "norm",
            [("text", InputValue::Ref(Ref::new("a", "text")))],
        )];
        assert_eq!(runtime.run(&tasks).unwrap_err(), UmpError::Cycle);
        assert_eq!(calls.load(Ordering::Relaxed), 0);
        assert!(runtime.events.is_empty());
    }

    #[test]
    fn rejects_unknown_dependency() {
        let mut runtime = Runtime::default();
        assert_eq!(
            runtime
                .run(&[Task::new(
                    "a",
                    "norm",
                    [("text", InputValue::Ref(Ref::new("b", "text")))]
                )])
                .unwrap_err(),
            UmpError::UnknownDependency
        );
    }

    #[test]
    fn rejects_schema_mismatch_before_handlers_run() {
        let calls = Arc::new(AtomicU64::new(0));
        let counted = calls.clone();
        let mut runtime = Runtime::default();
        runtime
            .register(
                manifest(
                    "normalizer",
                    "norm",
                    &[("text", JsonType::String)],
                    &[("text", JsonType::String)],
                ),
                handler(move |_| {
                    counted.fetch_add(1, Ordering::Relaxed);
                    Ok(serde_json::json!({"text":"ok"}))
                }),
            )
            .unwrap();
        let tasks = vec![Task::new(
            "a",
            "norm",
            [("text", InputValue::Literal(serde_json::json!(1)))],
        )];
        assert!(matches!(
            runtime.run(&tasks),
            Err(UmpError::InvalidInputType(_))
        ));
        assert_eq!(calls.load(Ordering::Relaxed), 0);
        assert!(runtime.events.is_empty());
    }

    #[test]
    fn rejects_incompatible_output_reference() {
        let mut runtime = Runtime::default();
        runtime
            .register(
                manifest("counter", "count", &[], &[("n", JsonType::Number)]),
                handler(|_| Ok(serde_json::json!({"n":1}))),
            )
            .unwrap();
        runtime
            .register(
                manifest(
                    "normalizer",
                    "norm",
                    &[("text", JsonType::String)],
                    &[("text", JsonType::String)],
                ),
                handler(|d| Ok(d)),
            )
            .unwrap();
        let tasks = vec![
            Task::new("a", "count", std::iter::empty::<(String, InputValue)>()),
            Task::new("b", "norm", [("text", InputValue::Ref(Ref::new("a", "n")))]),
        ];
        assert_eq!(
            runtime.run(&tasks).unwrap_err(),
            UmpError::IncompatibleReference
        );
        assert!(runtime.events.is_empty());
    }

    #[test]
    fn rejects_invalid_output_and_duplicate_capability() {
        let mut runtime = Runtime::default();
        runtime
            .register(
                manifest("counter", "count", &[], &[("n", JsonType::Number)]),
                handler(|_| Ok(serde_json::json!({"n":true}))),
            )
            .unwrap();
        assert!(matches!(
            runtime.run(&[Task::new(
                "a",
                "count",
                std::iter::empty::<(String, InputValue)>(),
            )]),
            Err(UmpError::InvalidOutput(_))
        ));
        assert!(runtime.events.is_empty());
        assert_eq!(
            runtime.register(
                manifest("another", "count", &[], &[]),
                handler(|_| Ok(serde_json::json!({})))
            ),
            Err(UmpError::DuplicateCapabilityOrIdentity)
        );
    }

    #[test]
    fn rejects_unavailable_and_wrong_provisioned_capability() {
        let mut runtime = Runtime::default();
        let task = [Task::new(
            "a",
            "missing",
            std::iter::empty::<(String, InputValue)>(),
        )];
        assert_eq!(
            runtime.run(&task).unwrap_err(),
            UmpError::CapabilityUnavailable("missing".into())
        );
        runtime.provisioner = Some(Arc::new(|_| {
            Some((
                manifest("wrong", "not-missing", &[], &[]),
                handler(|_| Ok(serde_json::json!({}))),
            ))
        }));
        assert_eq!(
            runtime.run(&task).unwrap_err(),
            UmpError::WrongProvisionedCapability
        );
    }
}
