//! Process events: what the services of the suite are running, so every product can show it in
//! its notification bar. Services publish with `POST /v1/events` and read with `GET /v1/events`.
//! The store lives in memory and is bounded: it is a live view, not a history (audit trails belong
//! to the services that ran the work).
use serde::Deserialize;
use serde_json::{json, Value};
use std::sync::{Mutex, OnceLock};
use std::time::{SystemTime, UNIX_EPOCH};

pub const MAX_BODY_BYTES: usize = 16 * 1024;
const MAX_EVENTS: usize = 500;
/// Finished processes are dropped after a day.
const FINISHED_TTL: u64 = 24 * 3600;
/// Finished processes stay in the bar for a quarter of an hour.
const RECENT: u64 = 15 * 60;
const DEFAULT_LIMIT: usize = 10;
const MAX_LIMIT: usize = 20;

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum State {
    Queued,
    Running,
    Succeeded,
    Failed,
    Cancelled,
}

impl State {
    fn active(self) -> bool {
        matches!(self, State::Queued | State::Running)
    }

    fn label(self) -> &'static str {
        match self {
            State::Queued => "queued",
            State::Running => "running",
            State::Succeeded => "succeeded",
            State::Failed => "failed",
            State::Cancelled => "cancelled",
        }
    }
}

#[derive(Debug, Default, Deserialize)]
#[serde(deny_unknown_fields)]
struct Audience {
    #[serde(default)]
    users: Vec<String>,
    #[serde(default)]
    owner: bool,
    #[serde(default)]
    all: bool,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Published {
    id: String,
    #[serde(default)]
    service: Option<String>,
    title: String,
    #[serde(default)]
    detail: String,
    state: State,
    #[serde(default)]
    progress: Option<u8>,
    #[serde(default)]
    audience: Audience,
    #[serde(default)]
    link: Option<String>,
}

#[derive(Clone, Debug)]
struct Event {
    service: String,
    id: String,
    title: String,
    detail: String,
    state: State,
    progress: Option<u8>,
    users: Vec<String>,
    owner: bool,
    all: bool,
    link: Option<String>,
    started_at: u64,
    updated_at: u64,
}

impl Event {
    fn visible_to(&self, user: &str, owner: bool) -> bool {
        self.all
            || (owner && self.owner)
            || (!user.is_empty() && self.users.iter().any(|u| u == user))
    }

    fn json(&self) -> Value {
        json!({
            "id": self.id,
            "service": self.service,
            "title": self.title,
            "detail": self.detail,
            "state": self.state.label(),
            "progress": self.progress,
            "link": self.link,
            "started_at": self.started_at,
            "updated_at": self.updated_at,
        })
    }
}

#[derive(Default)]
pub struct Store {
    events: Mutex<Vec<Event>>,
}

fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |d| d.as_secs())
}

fn short(value: &str, max: usize) -> String {
    value
        .trim()
        .chars()
        .filter(|c| !c.is_control())
        .take(max)
        .collect()
}

fn is_name(value: &str, max: usize, extra: &[u8]) -> bool {
    !value.is_empty()
        && value.len() <= max
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || extra.contains(&b))
}

/// Only https links, or plain http to the local host, without characters that could break out of
/// an attribute in the pages that render them.
fn clean_link(link: &str) -> Option<String> {
    let link = link.trim();
    let allowed = link.starts_with("https://")
        || link.starts_with("http://127.0.0.1")
        || link.starts_with("http://localhost");
    (allowed
        && link.len() <= 300
        && link
            .bytes()
            .all(|b| b.is_ascii_graphic() && !b"\"'<>`\\".contains(&b)))
    .then(|| link.to_owned())
}

impl Store {
    pub fn global() -> &'static Store {
        static STORE: OnceLock<Store> = OnceLock::new();
        STORE.get_or_init(Store::default)
    }

    /// Inserts or updates the event of (`service`, `id`). Over mTLS the caller's certificate names
    /// the service; the body's `service` only counts on a plain-text (test) runtime.
    pub fn publish(&self, body: &[u8], caller: Option<&str>) -> Result<Value, String> {
        self.publish_at(body, caller, now())
    }

    fn publish_at(&self, body: &[u8], caller: Option<&str>, at: u64) -> Result<Value, String> {
        if body.len() > MAX_BODY_BYTES {
            return Err("event too large".into());
        }
        let published: Published =
            serde_json::from_slice(body).map_err(|e| format!("invalid event: {e}"))?;
        let service = caller
            .map(str::to_owned)
            .or(published.service)
            .ok_or("service is required")?;
        if !is_name(&service, 40, b"-_") {
            return Err("invalid service".into());
        }
        if !is_name(&published.id, 80, b"-_.:") {
            return Err("invalid id".into());
        }
        let title = short(&published.title, 120);
        if title.is_empty() {
            return Err("title is required".into());
        }
        if published.progress.is_some_and(|p| p > 100) {
            return Err("progress must be between 0 and 100".into());
        }
        let users = published.audience.users;
        if users.len() > 50 || users.iter().any(|u| !is_name(u, 64, b"-_.:@")) {
            return Err("invalid audience".into());
        }
        let link = match published.link.as_deref() {
            None | Some("") => None,
            Some(link) => Some(clean_link(link).ok_or("invalid link")?),
        };
        let mut events = self.events.lock().unwrap_or_else(|e| e.into_inner());
        let started_at = events
            .iter()
            .find(|e| e.service == service && e.id == published.id)
            .map_or(at, |e| e.started_at);
        events.retain(|e| !(e.service == service && e.id == published.id));
        let event = Event {
            service,
            id: published.id,
            title,
            detail: short(&published.detail, 300),
            state: published.state,
            progress: published.progress,
            users,
            owner: published.audience.owner,
            all: published.audience.all,
            link,
            started_at,
            updated_at: at,
        };
        let reply = event.json();
        events.push(event);
        prune(&mut events, at);
        Ok(reply)
    }

    /// Events one user may see: running ones first, then those finished in the last minutes.
    pub fn list(&self, user: &str, owner: bool, limit: Option<usize>) -> Value {
        self.list_at(user, owner, limit, now())
    }

    fn list_at(&self, user: &str, owner: bool, limit: Option<usize>, at: u64) -> Value {
        let limit = limit.unwrap_or(DEFAULT_LIMIT).clamp(1, MAX_LIMIT);
        let mut events = self.events.lock().unwrap_or_else(|e| e.into_inner());
        prune(&mut events, at);
        let mut visible: Vec<&Event> = events
            .iter()
            .filter(|e| e.visible_to(user, owner))
            .filter(|e| e.state.active() || at.saturating_sub(e.updated_at) <= RECENT)
            .collect();
        visible.sort_by(|a, b| {
            b.state
                .active()
                .cmp(&a.state.active())
                .then(b.updated_at.cmp(&a.updated_at))
        });
        let active = visible.iter().filter(|e| e.state.active()).count();
        json!({
            "active": active,
            "events": visible.into_iter().take(limit).map(Event::json).collect::<Vec<_>>(),
        })
    }
}

/// Drops finished events older than a day and keeps the store within its bound, giving up
/// finished events before active ones.
fn prune(events: &mut Vec<Event>, at: u64) {
    events.retain(|e| e.state.active() || at.saturating_sub(e.updated_at) <= FINISHED_TTL);
    while events.len() > MAX_EVENTS {
        let oldest = events
            .iter()
            .enumerate()
            .min_by_key(|(_, e)| (e.state.active(), e.updated_at))
            .map(|(i, _)| i);
        match oldest {
            Some(i) => events.remove(i),
            None => break,
        };
    }
}

/// Parses `user`, `owner` and `limit` from a query string. Values are opaque ids, so only
/// unreserved characters (and `%40` for `@`) are accepted.
pub fn query(query: &str) -> (String, bool, Option<usize>) {
    let mut user = String::new();
    let mut owner = false;
    let mut limit = None;
    for pair in query.split('&') {
        let (name, value) = pair.split_once('=').unwrap_or((pair, ""));
        match name {
            "user" => {
                let value = value.replace("%40", "@");
                if is_name(&value, 64, b"-_.:@") {
                    user = value;
                }
            }
            "owner" => owner = value == "1" || value == "true",
            "limit" => limit = value.parse().ok(),
            _ => {}
        }
    }
    (user, owner, limit)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn publish(store: &Store, body: Value, caller: Option<&str>, at: u64) -> Result<Value, String> {
        store.publish_at(body.to_string().as_bytes(), caller, at)
    }

    fn event(id: &str, state: &str, audience: Value) -> Value {
        json!({"id": id, "service": "svc", "title": format!("Proceso {id}"), "state": state, "audience": audience})
    }

    #[test]
    fn each_user_sees_only_their_processes() {
        let store = Store::default();
        publish(
            &store,
            event("a", "running", json!({"users": ["u1"]})),
            None,
            100,
        )
        .unwrap();
        publish(
            &store,
            event("b", "running", json!({"owner": true})),
            None,
            100,
        )
        .unwrap();
        publish(
            &store,
            event("c", "running", json!({"all": true})),
            None,
            100,
        )
        .unwrap();
        let ids = |user, owner| {
            store.list_at(user, owner, None, 100)["events"]
                .as_array()
                .unwrap()
                .iter()
                .map(|e| e["id"].as_str().unwrap().to_owned())
                .collect::<Vec<_>>()
        };
        let mut u1 = ids("u1", false);
        u1.sort();
        assert_eq!(u1, ["a", "c"]);
        let mut owner = ids("u9", true);
        owner.sort();
        assert_eq!(owner, ["b", "c"]);
        assert_eq!(ids("", false), ["c"]);
    }

    #[test]
    fn updates_keep_the_start_and_the_certificate_names_the_service() {
        let store = Store::default();
        let spoofed = json!({"id": "x", "service": "vault", "title": "T", "state": "running", "audience": {"all": true}});
        publish(&store, spoofed.clone(), Some("security-agent"), 10).unwrap();
        let mut done = spoofed;
        done["state"] = json!("succeeded");
        done["progress"] = json!(100);
        publish(&store, done, Some("security-agent"), 20).unwrap();
        let listed = store.list_at("", false, None, 30);
        let events = listed["events"].as_array().unwrap();
        assert_eq!(events.len(), 1);
        assert_eq!(events[0]["service"], "security-agent");
        assert_eq!(events[0]["started_at"], 10);
        assert_eq!(events[0]["updated_at"], 20);
        assert_eq!(listed["active"], 0);
    }

    #[test]
    fn active_processes_come_first_and_finished_ones_fade() {
        let store = Store::default();
        publish(
            &store,
            event("old", "succeeded", json!({"all": true})),
            None,
            0,
        )
        .unwrap();
        publish(
            &store,
            event("done", "failed", json!({"all": true})),
            None,
            1000,
        )
        .unwrap();
        publish(
            &store,
            event("run", "running", json!({"all": true})),
            None,
            900,
        )
        .unwrap();
        let listed = store.list_at("", false, None, 1000);
        let ids: Vec<_> = listed["events"]
            .as_array()
            .unwrap()
            .iter()
            .map(|e| e["id"].as_str().unwrap())
            .collect();
        assert_eq!(ids, ["run", "done"]);
        store.list_at("", false, None, 1000 + FINISHED_TTL + 1);
        assert_eq!(store.events.lock().unwrap().len(), 1);
    }

    #[test]
    fn hostile_or_malformed_events_are_refused() {
        let store = Store::default();
        let mut bad = event("a", "running", json!({}));
        bad["link"] = json!("javascript:alert(1)");
        assert!(publish(&store, bad, None, 0).is_err());
        let mut quote = event("a", "running", json!({}));
        quote["link"] = json!("https://x/\"onmouseover=1");
        assert!(publish(&store, quote, None, 0).is_err());
        assert!(publish(&store, event("a b", "running", json!({})), None, 0).is_err());
        assert!(publish(&store, event("a", "exploded", json!({})), None, 0).is_err());
        let mut over = event("a", "running", json!({}));
        over["progress"] = json!(101);
        assert!(publish(&store, over, None, 0).is_err());
        let mut no_service = event("a", "running", json!({}));
        no_service.as_object_mut().unwrap().remove("service");
        assert!(publish(&store, no_service, None, 0).is_err());
        assert!(store
            .publish_at(&vec![b' '; MAX_BODY_BYTES + 1], None, 0)
            .is_err());
    }

    #[test]
    fn the_store_stays_bounded_and_keeps_running_work() {
        let store = Store::default();
        publish(
            &store,
            event("keep", "running", json!({"all": true})),
            None,
            0,
        )
        .unwrap();
        for i in 0..MAX_EVENTS + 20 {
            publish(
                &store,
                event(&format!("e{i}"), "succeeded", json!({"all": true})),
                None,
                1 + i as u64,
            )
            .unwrap();
        }
        let events = store.events.lock().unwrap();
        assert_eq!(events.len(), MAX_EVENTS);
        assert!(events.iter().any(|e| e.id == "keep"));
    }

    #[test]
    fn queries_accept_only_opaque_ids() {
        assert_eq!(
            query("user=u-1&owner=1&limit=5"),
            ("u-1".into(), true, Some(5))
        );
        assert_eq!(query("user=a%40b.c"), ("a@b.c".into(), false, None));
        assert_eq!(
            query("user=%3Cscript%3E&owner=0"),
            (String::new(), false, None)
        );
    }
}
