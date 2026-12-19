//! Jet records displayed in the fleet and Conversation views.

pub use jet_client::coding::Instance;
use jet_client::{api::Reference, coding::transcript::Transcript};

pub fn label(reference: &Reference) -> &str {
    reference.label.as_deref().unwrap_or(&reference.id)
}

pub type Conversation = Transcript;

use jet_client::coding::directory::{Directory, Host};

pub struct Fleet {
    pub rows: Vec<Row>,
}

pub enum Row {
    Host(Host, usize),
    Thread(Instance),
}

impl Row {
    pub fn instance(&self) -> Option<&Instance> {
        match self {
            Self::Host(..) => None,
            Self::Thread(item) => Some(item),
        }
    }

    pub fn target(&self) -> &str {
        match self {
            Self::Host(host, _) => &host.id,
            Self::Thread(item) => &item.target.id,
        }
    }
}

impl From<Directory> for Fleet {
    fn from(directory: Directory) -> Self {
        let mut rows = Vec::new();
        let mut threads = directory.items.into_iter().peekable();
        for host in directory.hosts {
            let start = rows.len();
            while let Some(item) = threads.next_if(|item| item.target.id == host.id) {
                rows.push(Row::Thread(item));
            }
            rows.insert(start, Row::Host(host, rows.len() - start));
        }
        Self { rows }
    }
}

impl Fleet {
    pub fn find(&self, id: &str) -> Option<usize> {
        self.rows
            .iter()
            .position(|row| row.instance().is_some_and(|i| i.id == id))
    }
}

pub fn page_path(resource: &str, lifecycle: Option<&str>, cursor: Option<&str>) -> String {
    let mut query = url::form_urlencoded::Serializer::new(String::new());
    query.append_pair("limit", "50");
    if let Some(lifecycle) = lifecycle {
        query.append_pair("lifecycle", lifecycle);
    }
    if let Some(cursor) = cursor {
        query.append_pair("cursor", cursor);
    }
    format!("{resource}?{}", query.finish())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_hosts_are_selectable_and_do_not_shift_thread_identity() {
        let host = |name: &str| Host {
            id: name.into(),
            label: name.into(),
            address: name.into(),
            transport: "local".into(),
            offline: false,
            tool: "Test".into(),
        };
        let item = Instance {
            id: "session".into(),
            target: Reference {
                id: "two".into(),
                label: None,
            },
            label: "Test".into(),
            tool_name: "Tool".into(),
            workspace: "/project".into(),
            status: "idle".into(),
            reachability: "reachable".into(),
            model: String::new(),
            effort: String::new(),
            waiting_for_decision: false,
        };
        let fleet = Fleet::from(Directory {
            hosts: vec![host("one"), host("two")],
            items: vec![item],
        });
        assert!(matches!(fleet.rows[0], Row::Host(_, 0)));
        assert!(matches!(fleet.rows[1], Row::Host(_, 1)));
        assert_eq!(fleet.find("session"), Some(2));
        assert_eq!(fleet.rows[2].target(), "two");
    }

    #[test]
    fn page_path_retains_the_lifecycle_and_encodes_the_server_cursor() {
        assert_eq!(
            page_path("instances", Some("ended"), Some("a+/=?")),
            "instances?limit=50&lifecycle=ended&cursor=a%2B%2F%3D%3F"
        );
    }
}
