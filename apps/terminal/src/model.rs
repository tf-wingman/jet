//! Jet records displayed in the fleet and Conversation views.

pub use jet_client::coding::Instance;
use jet_client::{api::Reference, coding::transcript::Transcript};

pub fn label(reference: &Reference) -> &str {
    reference.label.as_deref().unwrap_or(&reference.id)
}

pub type Conversation = Transcript;

use jet_client::coding::directory::{Directory, Host, SelectionChange, reconcile};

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
    pub fn session(&self, target: &str) -> Option<&Host> {
        self.rows.iter().find_map(|row| match row {
            Row::Host(host, _) if host.id == target => Some(host),
            _ => None,
        })
    }

    pub fn selection_change(&self, selected: &Instance, ended: bool) -> SelectionChange<'_> {
        let hosts = self.rows.iter().filter_map(|row| match row {
            Row::Host(host, _) => Some(host),
            Row::Thread(_) => None,
        });
        reconcile(
            selected,
            ended,
            hosts,
            self.rows.iter().filter_map(Row::instance),
        )
    }

    pub fn locate(&self, row: &Row) -> Option<usize> {
        match row {
            Row::Thread(thread) => self.find(&thread.id),
            Row::Host(host, _) => self.rows.iter().position(|row| row.target() == host.id),
        }
    }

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

    fn directory(ids: &[&str]) -> Fleet {
        let host = |name: &str| Host {
            id: name.into(),
            label: name.into(),
            address: name.into(),
            transport: "local".into(),
            offline: false,
            direct: true,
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
        Fleet::from(Directory {
            hosts: vec![host("one"), host("two")],
            items: ids
                .iter()
                .map(|id| Instance {
                    id: id.to_string(),
                    ..item.clone()
                })
                .collect(),
        })
    }

    #[test]
    fn empty_hosts_are_selectable_and_do_not_shift_thread_identity() {
        let fleet = directory(&["session"]);
        assert!(matches!(fleet.rows[0], Row::Host(_, 0)));
        assert!(matches!(fleet.rows[1], Row::Host(_, 1)));
        assert_eq!(fleet.find("session"), Some(2));
        assert_eq!(fleet.rows[2].target(), "two");
    }

    #[test]
    fn refresh_preserves_navigation_and_keeps_drafts_with_their_original_thread() {
        use crate::{App, LastThread, Options, Reply};
        use clap::Parser;
        use uuid::Uuid;
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("jet.toml");
        let mut app = App::new(Options::parse_from([
            "jet",
            "--config",
            path.to_str().unwrap(),
        ]))
        .unwrap();
        let old = Uuid::new_v4().to_string();
        let new = Uuid::new_v4().to_string();
        let saved = LastThread::new(&app.prefs, &app.endpoint_identity);
        let refresh =
            |app: &mut App, ids: &[&str]| app.reply(Ok(Reply::Fleet(directory(ids), None)));
        refresh(&mut app, &[&old]);
        app.draft_mut().unwrap().text =
            jet_terminal::textarea::TextArea::new("private draft".into());
        app.toggle_threads();
        app.selection.select(Some(1));
        refresh(&mut app, &[&new, &old]);
        assert_eq!(app.selection.selected(), Some(1));
        assert_eq!(app.current().unwrap().id, old);
        assert_eq!(app.draft().unwrap().text.text(), "private draft");
        refresh(&mut app, &[&new]);
        assert_eq!(app.current().unwrap().id, new);
        assert_eq!(saved.load().unwrap().to_string(), new);
        assert!(app.draft().is_none_or(|d| d.text.text().is_empty()));
        refresh(&mut app, &[]);
        assert!(!app.reading);
        assert!(app.inspected.is_none());
        assert!(saved.load().is_none());
    }

    #[test]
    fn commands_respect_drafts_and_keep_side_answers_out_of_the_thread() {
        use crate::{
            App, CommandResult, KeyCode, KeyEvent, KeyModifiers, Options, Reply, WriteReply,
        };
        use clap::Parser;
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("jet.toml");
        let mut app = App::new(Options::parse_from([
            "jet",
            "--config",
            path.to_str().unwrap(),
        ]))
        .unwrap();
        app.reply(Ok(Reply::Fleet(directory(&["original"]), None)));
        app.coding_enabled = true;
        app.compose();
        app.draft_mut().unwrap().text.insert("/b");
        app.key(KeyEvent::new(KeyCode::Tab, KeyModifiers::NONE));
        app.draft_mut().unwrap().text.insert("Why?");
        app.insert_command("/fork");
        assert_eq!(app.draft().unwrap().text.text(), "/btw Why?");
        assert!(app.error.take().is_some());
        let origin = app.scope().unwrap();
        app.write_reply(WriteReply::Command(
            origin.clone(),
            Ok(CommandResult::Side {
                answer: "**Because**".into(),
            }),
        ));
        assert!(app.preview.visible);
        assert_eq!(app.preview.file.as_ref().unwrap().source(), "**Because**");
        assert_eq!(app.draft().unwrap().text.text(), "");
        assert!(app.transcript.is_none());
        assert_eq!(app.scope().unwrap(), origin);
        app.coding_enabled = false;
        let fork = Instance {
            id: "fork".into(),
            ..app.current().unwrap().clone()
        };
        app.write_reply(WriteReply::Command(
            origin.clone(),
            Ok(CommandResult::Fork {
                instance: Box::new(fork),
            }),
        ));
        assert_eq!(app.current().unwrap().id, "fork");
        assert!(app.preview.file.is_none());
        app.write_reply(WriteReply::Command(
            origin,
            Ok(CommandResult::Side {
                answer: "late".into(),
            }),
        ));
        assert!(!app.preview.visible);
    }

    #[test]
    fn page_path_retains_the_lifecycle_and_encodes_the_server_cursor() {
        assert_eq!(
            page_path("instances", Some("ended"), Some("a+/=?")),
            "instances?limit=50&lifecycle=ended&cursor=a%2B%2F%3D%3F"
        );
    }
}
