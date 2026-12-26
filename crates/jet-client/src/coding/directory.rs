//! Complete session directory shared by native clients.
use super::Instance;
use crate::api::ServiceClient;
use anyhow::{Result, ensure};
use serde::Deserialize;
use std::collections::{HashMap, HashSet};
use std::time::Duration;

pub const REFRESH_INTERVAL: Duration = Duration::from_secs(10);

#[derive(Deserialize, PartialEq, Eq)]
pub struct Host {
    pub id: String,
    pub label: String,
    pub address: String,
    pub transport: String,
    #[serde(default)]
    pub direct: bool,
    pub tool: String,
    pub offline: bool,
}

pub(super) fn route_label(transport: &str) -> &'static str {
    match transport {
        "local" => "Local",
        "ssh" => "SSH",
        url if url.starts_with("https://") || url.starts_with("http://") => "Jet Server",
        _ => "Offline",
    }
}

impl Host {
    pub fn route(&self) -> &'static str {
        if self.offline {
            "Offline"
        } else {
            route_label(&self.transport)
        }
    }

    pub fn name(&self) -> String {
        format!("{}:{}", self.address, self.tool)
    }

    pub fn description(&self) -> String {
        format!("{} · {}", self.tool, self.route())
    }
}

#[derive(Default, PartialEq, Eq)]
pub struct Directory {
    pub hosts: Vec<Host>,
    pub items: Vec<Instance>,
}

pub enum SelectionChange<'a> {
    Keep,
    Open(&'a Instance),
    Clear,
}

/// Reconcile a previously listed or unavailable thread against a complete directory.
/// A failed page marks its whole host offline. Its cached rows cannot prove deletion.
pub fn reconcile<'a>(
    selected: &Instance,
    ended: bool,
    hosts: impl IntoIterator<Item = &'a Host>,
    items: impl IntoIterator<Item = &'a Instance>,
) -> SelectionChange<'a> {
    if (selected.status == "ended") != ended
        || !hosts
            .into_iter()
            .any(|host| host.id == selected.target.id && !host.offline)
    {
        return SelectionChange::Keep;
    }
    let mut first = None;
    let mut same_workspace = None;
    for item in items
        .into_iter()
        .filter(|item| item.target.id == selected.target.id)
    {
        if item.id == selected.id {
            return SelectionChange::Keep;
        }
        first.get_or_insert(item);
        if item.workspace == selected.workspace {
            same_workspace.get_or_insert(item);
        }
    }
    same_workspace
        .or(first)
        .map_or(SelectionChange::Clear, SelectionChange::Open)
}

#[derive(Deserialize)]
struct Batch {
    #[serde(default)]
    hosts: Vec<Host>,
    items: Vec<Instance>,
    next_cursor: Option<String>,
}

impl Directory {
    pub async fn load(client: &ServiceClient, ended: bool) -> Result<Self> {
        let lifecycle = if ended { "ended" } else { "open" };
        let root = format!("instances?limit=50&lifecycle={lifecycle}");
        let mut path = root.clone();
        let mut directory = Self::default();
        let mut cursors = HashSet::new();
        let mut seen = HashSet::new();
        loop {
            let page: Batch = client.get(&path).await?;
            directory.append(page.hosts, page.items, &mut seen);
            let Some(cursor) = page.next_cursor.filter(|c| !c.is_empty()) else {
                break;
            };
            let query = url::form_urlencoded::Serializer::new(String::new())
                .append_pair("cursor", &cursor)
                .finish();
            ensure!(cursors.insert(cursor), "The host repeated a thread cursor.");
            path = format!("{root}&{query}");
        }
        directory.group();
        Ok(directory)
    }

    fn append(&mut self, hosts: Vec<Host>, items: Vec<Instance>, seen: &mut HashSet<String>) {
        for host in hosts {
            if let Some(saved) = self.hosts.iter_mut().find(|h| h.id == host.id) {
                saved.offline |= host.offline;
                saved.direct &= host.direct;
            } else {
                self.hosts.push(host);
            }
        }
        for item in items {
            // Older services included only the thread's connection reference.
            if !self.hosts.iter().any(|host| host.id == item.target.id) {
                let label = item
                    .target
                    .label
                    .clone()
                    .unwrap_or_else(|| item.target.id.clone());
                self.hosts.push(Host {
                    id: item.target.id.clone(),
                    address: label.clone(),
                    label,
                    transport: "ssh".into(),
                    direct: false,
                    tool: item.tool_name.clone(),
                    offline: item.reachability == "offline",
                });
            }
            if seen.insert(item.id.clone()) {
                self.items.push(item);
            }
        }
    }

    fn group(&mut self) {
        self.hosts.sort_by(|a, b| a.address.cmp(&b.address));
        let order: HashMap<_, _> = self
            .hosts
            .iter()
            .enumerate()
            .map(|(i, h)| (&h.id, i))
            .collect();
        self.items.sort_by_key(|item| order[&item.target.id]);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn session_identity_does_not_change_with_its_route() {
        let mut session: Host = serde_json::from_value(json!({
            "id":"one", "address":"dev@host", "tool":"Codex", "label":"Local",
            "transport":"ssh", "offline":false
        }))
        .unwrap();
        assert_eq!(session.description(), "Codex · SSH");
        session.transport = "https://relay.example.org".into();
        assert_eq!(session.description(), "Codex · Jet Server");
        session.offline = true;
        assert_eq!(session.route(), "Offline");
        assert_eq!(session.name(), "dev@host:Codex");
    }

    fn item(id: &str, host: &str) -> Instance {
        serde_json::from_value(json!({
            "id": id, "target":{"id":host,"label":host}, "workspace":"/work", "label":"Test",
            "model":"", "tool_name":"Tool", "status":"idle", "reachability":"reachable"
        }))
        .unwrap()
    }

    #[test]
    fn missing_selection_prefers_its_workspace_and_never_crosses_connections() {
        let mut directory = Directory::default();
        let old = item("old", "a");
        let mut other = item("other", "a");
        other.workspace = "/other".into();
        directory.append(
            vec![],
            vec![item("one", "b"), other, item("new", "a")],
            &mut HashSet::new(),
        );
        let change = |items| reconcile(&old, false, &directory.hosts, items);
        assert!(matches!(change(&directory.items[..]), SelectionChange::Open(i) if i.id == "new"));
        assert!(
            matches!(change(&directory.items[..2]), SelectionChange::Open(i) if i.id == "other")
        );
        assert!(matches!(
            change(&directory.items[..1]),
            SelectionChange::Clear
        ));
    }

    #[test]
    fn another_lifecycle_or_an_offline_page_cannot_remove_the_selection() {
        let mut directory = Directory::default();
        let old = item("old", "a");
        directory.append(vec![], vec![item("new", "a")], &mut HashSet::new());
        assert!(matches!(
            reconcile(&old, true, &directory.hosts, &directory.items),
            SelectionChange::Keep
        ));
        directory.hosts[0].offline = true;
        assert!(matches!(
            reconcile(&old, false, &directory.hosts, &directory.items),
            SelectionChange::Keep
        ));
    }

    #[test]
    fn later_pages_stay_with_their_host_and_do_not_duplicate_threads() {
        let mut directory = Directory::default();
        let mut seen = HashSet::new();
        directory.append(vec![], vec![item("1", "a"), item("2", "b")], &mut seen);
        directory.append(vec![], vec![item("1", "a"), item("3", "a")], &mut seen);
        directory.group();
        assert!(matches!(
            reconcile(&item("3", "a"), false, &directory.hosts, &directory.items),
            SelectionChange::Keep
        ));
        assert_eq!(
            directory.items.iter().map(|i| &*i.id).collect::<Vec<_>>(),
            ["1", "3", "2"]
        );
    }
}
