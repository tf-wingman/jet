//! Complete host directory shared by native clients.
use super::Instance;
use crate::api::ServiceClient;
use anyhow::{Result, ensure};
use serde::Deserialize;
use std::collections::{HashMap, HashSet};

#[derive(Deserialize)]
pub struct Host {
    pub id: String,
    pub label: String,
    pub address: String,
    pub transport: String,
    pub tool: String,
    pub offline: bool,
}

impl Host {
    pub fn description(&self) -> String {
        let mode = if self.transport == "local" {
            "Local"
        } else {
            "SSH"
        };
        let state = if self.offline { "Offline" } else { "Connected" };
        format!("{mode} · {} · {state}", self.tool)
    }
}

#[derive(Default)]
pub struct Directory {
    pub hosts: Vec<Host>,
    pub items: Vec<Instance>,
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
    fn later_pages_stay_with_their_host_and_do_not_duplicate_threads() {
        let item = |id, host| {
            serde_json::from_value(json!({
                "id": id, "target":{"id":host,"label":host}, "workspace":"/work", "label":"Test",
                "model":"", "tool_name":"Tool", "status":"idle", "reachability":"reachable"
            }))
            .unwrap()
        };
        let mut directory = Directory::default();
        let mut seen = HashSet::new();
        directory.append(vec![], vec![item("1", "a"), item("2", "b")], &mut seen);
        directory.append(vec![], vec![item("1", "a"), item("3", "a")], &mut seen);
        directory.group();
        assert_eq!(
            directory.items.iter().map(|i| &*i.id).collect::<Vec<_>>(),
            ["1", "3", "2"]
        );
    }
}
