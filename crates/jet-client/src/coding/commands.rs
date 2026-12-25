//! Thread-local operations shared by the desktop and terminal composers.

use super::Instance;
use crate::api::{Method, ServiceClient};
use anyhow::{Result, ensure};
use serde::Deserialize;
use serde_json::json;
use uuid::Uuid;

#[derive(Clone, Copy, Debug, Deserialize)]
pub struct ContextUsage {
    pub used: u64,
    pub limit: Option<u64>,
}

impl ContextUsage {
    pub fn label(self) -> String {
        match self.limit.filter(|n| *n > 0) {
            Some(limit) if self.used > 0 && self.used.saturating_mul(100) < limit => {
                "Context <1%".into()
            }
            Some(limit) => format!(
                "Context {:.0}%",
                self.used.min(limit) as f64 * 100.0 / limit as f64
            ),
            None => format!("{} tokens", self.used),
        }
    }

    pub fn details(self) -> String {
        match self.limit.filter(|n| *n > 0) {
            Some(limit) => format!(
                "{} of {limit} context tokens used · {} remaining",
                self.used,
                limit.saturating_sub(self.used)
            ),
            None => format!("{} context tokens used", self.used),
        }
    }
}

pub const COMMANDS: [(&str, &str); 3] = [
    ("/btw", "Ask a side question"),
    ("/fork", "Continue in a separate thread"),
    ("/compact", "Summarize earlier messages"),
];

#[derive(Clone)]
pub struct ThreadCommand {
    pub name: &'static str,
    pub text: String,
    key: Uuid,
}

#[derive(Deserialize)]
#[serde(untagged)]
pub enum CommandResult {
    Side { answer: String },
    Fork { instance: Box<Instance> },
    Notice { message: String },
}

impl ThreadCommand {
    pub fn parse(input: &str, attached: bool) -> Result<Option<Self>> {
        let (head, argument) = input.split_once(char::is_whitespace).unwrap_or((input, ""));
        let Some(&(slash, _)) = COMMANDS.iter().find(|(cmd, _)| *cmd == head) else {
            return Ok(None);
        };
        ensure!(!attached, "Remove attachments before using a command.");
        let argument = argument.trim();
        if slash == "/btw" {
            ensure!(!argument.is_empty(), "Add a question after /btw.");
        } else {
            ensure!(argument.is_empty(), "{slash} takes no arguments.");
        }
        Ok(Some(Self {
            name: &slash[1..],
            text: argument.into(),
            key: Uuid::new_v4(),
        }))
    }

    #[cfg(unix)]
    pub async fn run(&self, instance: &str) -> Result<CommandResult> {
        // A side question waits for a complete answer before returning.
        ServiceClient::local_with_timeout(125)?
            .command(
                Method::POST,
                &format!("instances/{instance}/commands"),
                &json!({"name": self.name, "text": self.text, "key": self.key.to_string()}),
                &self.key.to_string(),
                None,
            )
            .await
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn slash_commands_do_not_capture_paths_or_lose_attachments() {
        for path in ["/src/lib.rs", "/forked", "/btw/file", "Explain /fork"] {
            assert!(ThreadCommand::parse(path, false).unwrap().is_none());
        }
        for invalid in ["/btw", "/btw   ", "/fork extra", "/compact now"] {
            assert!(ThreadCommand::parse(invalid, false).is_err());
        }
        assert!(ThreadCommand::parse("/fork", true).is_err());
        let cmd = ThreadCommand::parse("/btw  Is this\n safe?", false)
            .unwrap()
            .unwrap();
        assert_eq!(cmd.name, "btw");
        assert_eq!(cmd.text, "Is this\n safe?");
        assert_eq!(cmd.clone().key, cmd.key);
    }

    #[test]
    fn usage_has_no_estimated_capacity() {
        let mut usage = ContextUsage {
            used: 91,
            limit: None,
        };
        assert_eq!(usage.label(), "91 tokens");
        usage.limit = Some(200);
        assert_eq!(usage.label(), "Context 46%");
        assert!(usage.details().contains("109 remaining"));
        usage.used = 1;
        assert_eq!(usage.label(), "Context <1%");
        usage.used = 0;
        assert_eq!(usage.label(), "Context 0%");
    }
}
