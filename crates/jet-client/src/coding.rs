//! Native desktop and terminal share these Coding API operations.

pub mod commands;
pub mod directory;
pub mod highlight;
pub mod preview;
pub mod sessions;
pub mod status;
pub mod transcript;
pub mod work;

use crate::api::{Method, Reference, ServiceClient};
use crate::ssh::Connector;
use anyhow::{Context, Result, bail};
use serde::{Deserialize, Serialize};
use serde_json::json;
use sha2::{Digest, Sha256};
use std::path::Path;
use tokio::io::{AsyncReadExt, AsyncSeekExt};
use tokio_util::io::ReaderStream;
use uuid::Uuid;

#[derive(Clone, Debug, Deserialize)]
pub struct CodingState {
    pub context: Option<commands::ContextUsage>,
    pub started_at_ms: Option<u64>,
    pub observed_revision: Option<String>,
    pub input_revision: Option<String>,
    pub queued_message: Option<String>,
    #[serde(default)]
    pub waiting_for_input: bool,
    pub actions: Vec<String>,
    pub turn: Option<TurnReceipt>,
    #[serde(default)]
    pub requests: Vec<Decision>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct TurnReceipt {
    pub request_id: String,
    pub instance_id: String,
    pub output_entry_id: Option<String>,
    pub state: String,
    pub error_code: Option<String>,
}

impl TurnReceipt {
    pub fn notice(&self) -> Option<String> {
        match &self.error_code {
            Some(message) => Some(format!("Turn {} · {message}", self.state)),
            None if matches!(self.state.as_str(), "interrupted" | "failed" | "uncertain") => {
                Some(format!("Turn {}", self.state))
            }
            None => None,
        }
    }
}

#[derive(Clone, Debug, Deserialize)]
pub struct Decision {
    pub id: String,
    pub request_id: String,
    pub question_entry_id: String,
    pub prompt: DecisionPrompt,
    pub choice: Option<String>,
    pub answer_entry_id: Option<String>,
    pub closed: bool,
}

#[derive(Clone, Debug, Deserialize)]
pub struct DecisionPrompt {
    pub title: String,
    pub detail: String,
    pub choices: Vec<Choice>,
    #[serde(default)]
    pub allow_text: bool,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Choice {
    pub id: String,
    pub label: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct CodingSnapshot {
    #[serde(flatten)]
    pub state: CodingState,
    pub text: String,
    pub work: Option<work::WorkSummary>,
}

pub async fn events(
    client: &ServiceClient,
    instance: &str,
    mut on_snapshot: impl FnMut(CodingSnapshot),
) -> Result<()> {
    let mut response = client
        .response(&format!("instances/{instance}/events"))
        .await?;
    let mut buffer = Vec::new();
    while let Some(chunk) = response.chunk().await? {
        buffer.extend_from_slice(&chunk);
        while let Some(end) = buffer.windows(2).position(|pair| pair == b"\n\n") {
            let frame = std::str::from_utf8(&buffer[..end]).context("Invalid Coding event")?;
            let mut kind = "";
            let mut data = "";
            for line in frame.lines() {
                if let Some(value) = line.strip_prefix("event: ") {
                    kind = value;
                }
                if let Some(value) = line.strip_prefix("data: ") {
                    data = value;
                }
            }
            if kind == "snapshot" {
                on_snapshot(serde_json::from_str(data).context("Invalid Coding snapshot")?);
            }
            if kind == "unavailable" {
                let error: crate::api::ApiFailure = serde_json::from_str(data)?;
                bail!("{}", error.message);
            }
            buffer.drain(..end + 2);
        }
        if buffer.len() > 8 * 1024 * 1024 {
            bail!("Coding event exceeds the buffer limit");
        }
    }
    bail!("Coding event stream disconnected")
}

pub async fn answer(
    client: &ServiceClient,
    instance: &str,
    request: &Decision,
    key: Uuid,
    choice: &str,
) -> Result<Decision> {
    client
        .command(
            Method::POST,
            &format!(
                "instances/{instance}/turns/{}/requests/{}/answer",
                request.request_id, request.id
            ),
            &json!({"choice": choice}),
            &key.to_string(),
            None,
        )
        .await
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Attachment {
    pub hash: String,
    pub filename: String,
}

#[derive(Clone, Debug)]
pub struct PendingInput {
    pub request_id: Uuid,
    pub text: String,
    pub attachments: Vec<Attachment>,
}

impl PendingInput {
    pub fn new(text: String, attachments: Vec<Attachment>) -> Self {
        Self {
            request_id: Uuid::new_v4(),
            text,
            attachments,
        }
    }

    pub async fn send(&self, client: &ServiceClient, instance: &str) -> Result<TurnReceipt> {
        let receipt = client
            .command(
                Method::POST,
                &format!("instances/{instance}/turns"),
                &json!({"text": self.text, "attachments": self.attachments}),
                &self.request_id.to_string(),
                None,
            )
            .await?;
        Self::confirmed(receipt)
    }

    pub async fn receipt(&self, client: &ServiceClient, instance: &str) -> Result<TurnReceipt> {
        let receipt = client
            .get(&format!("instances/{instance}/turns/{}", self.request_id))
            .await?;
        Self::confirmed(receipt)
    }

    fn confirmed(receipt: TurnReceipt) -> Result<TurnReceipt> {
        if receipt.state == "uncertain" {
            bail!("The tool did not confirm this message. Recover the send to check its status.");
        }
        Ok(receipt)
    }
}

#[derive(Clone, Deserialize, PartialEq, Eq)]
pub struct Instance {
    pub id: String,
    pub label: String,
    pub target: Reference,
    pub workspace: String,
    pub tool_name: String,
    pub model: String,
    #[serde(default)]
    pub effort: String,
    pub status: String,
    #[serde(default)]
    pub waiting_for_decision: bool,
    pub reachability: String,
}

#[derive(Clone, Debug, Default, Deserialize, PartialEq, Eq, Serialize)]
pub struct Selection {
    pub model: String,
    pub effort: String,
}

#[derive(Clone, Deserialize)]
pub struct ModelChoice {
    #[serde(rename = "id")]
    pub model: String,
    pub label: String,
    pub efforts: Vec<String>,
}

#[derive(Deserialize)]
struct Items<T> {
    items: Vec<T>,
}

pub async fn models(client: &ServiceClient, target_id: &str) -> Result<Vec<ModelChoice>> {
    let id = Uuid::parse_str(target_id)?;
    let mut choices = client
        .workspace_api()?
        .get::<Items<ModelChoice>>(&format!("targets/{id}/models"))
        .await?
        .items;
    for choice in &mut choices {
        if choice.efforts.is_empty() {
            choice.efforts.push("default".into());
        }
    }
    Ok(choices)
}

pub fn model_choices(mut choices: Vec<ModelChoice>, current: &Selection) -> Vec<ModelChoice> {
    if let Some(choice) = choices
        .iter_mut()
        .find(|choice| choice.model == current.model)
    {
        if !current.effort.is_empty() && !choice.efforts.contains(&current.effort) {
            choice.efforts.push(current.effort.clone());
        }
    } else if !current.model.is_empty() {
        choices.insert(
            0,
            ModelChoice {
                model: current.model.clone(),
                label: current.model.clone(),
                efforts: vec![if current.effort.is_empty() {
                    "default".into()
                } else {
                    current.effort.clone()
                }],
            },
        );
    }
    choices.retain(|choice| !choice.efforts.is_empty());
    choices
}

impl ModelChoice {
    pub fn effort_index(&self, preferred: &str) -> usize {
        self.efforts
            .iter()
            .position(|effort| effort == preferred)
            .or_else(|| {
                self.efforts
                    .iter()
                    .position(|effort| effort == "default" || effort == "medium")
            })
            .unwrap_or(0)
    }
}

#[derive(Clone)]
pub struct SettingsCommand {
    instance: String,
    etag: String,
    key: Uuid,
    selection: Selection,
}

impl SettingsCommand {
    pub fn new(instance: String, etag: String, selection: Selection) -> Self {
        Self {
            instance,
            etag,
            key: Uuid::new_v4(),
            selection,
        }
    }

    pub async fn send<T: serde::de::DeserializeOwned>(&self, client: &ServiceClient) -> Result<T> {
        client
            .command(
                Method::PATCH,
                &format!("instances/{}/settings", self.instance),
                &json!({"model": self.selection.model, "effort": self.selection.effort}),
                &self.key.to_string(),
                Some(&self.etag),
            )
            .await
    }
}

#[derive(Deserialize)]
pub struct ConnectionOption {
    pub id: String,
    label: String,
    #[serde(default)]
    pub transport: String,
    #[serde(default)]
    account: String,
    #[serde(default)]
    hostname: String,
    pub session_id: Option<String>,
    pub ssh_host: Option<String>,
    #[serde(default)]
    pub servers: Vec<String>,
    pub active_route: Option<String>,
    connector: Connector,
    #[serde(skip)]
    pub models: Vec<ModelChoice>,
}

impl ConnectionOption {
    pub fn address(&self) -> String {
        if self.account.is_empty() || self.hostname.is_empty() {
            return self.label.clone();
        }
        format!("{}@{}", self.account, self.hostname)
    }

    pub fn name(&self) -> String {
        let route = self.active_route.as_deref().unwrap_or(&self.transport);
        format!(
            "{}:{} · {}",
            self.address(),
            self.connector.name,
            directory::route_label(route)
        )
    }
}

pub struct ConnectionCatalog {
    pub targets: Vec<ConnectionOption>,
}

impl ConnectionCatalog {
    pub async fn load(client: &ServiceClient) -> Result<Self> {
        let mut targets = sessions::list(client).await?;
        // New threads can use the tool's defaults. Don't wait on every offline session in turn.
        let mut lookups = tokio::task::JoinSet::new();
        for (index, target) in targets.iter().enumerate() {
            if target.transport == "paired" && target.active_route.is_none() {
                continue;
            }
            let client = client.clone();
            let id = target.id.clone();
            lookups.spawn(async move { (index, models(&client, &id).await) });
        }
        let deadline = tokio::time::Instant::now() + std::time::Duration::from_secs(3);
        while let Ok(Some(result)) = tokio::time::timeout_at(deadline, lookups.join_next()).await {
            let (index, choices) = result?;
            targets[index].models = choices.unwrap_or_default();
        }
        Ok(Self { targets })
    }
}

#[derive(Clone, Serialize)]
pub struct InstanceDraft {
    pub target_id: String,
    pub label: String,
    pub workspace: String,
    #[serde(flatten)]
    pub settings: Option<Selection>,
}

impl InstanceDraft {
    pub async fn create<T: serde::de::DeserializeOwned>(
        &self,
        client: &ServiceClient,
        key: Uuid,
    ) -> Result<T> {
        let body = serde_json::to_value(self)?;
        client
            .command(Method::POST, "instances", &body, &key.to_string(), None)
            .await
    }
}

pub async fn upload(client: &ServiceClient, instance: &str, path: &Path) -> Result<Attachment> {
    let instance = Uuid::parse_str(instance)?;
    let filename = path
        .file_name()
        .and_then(|name| name.to_str())
        .context("Select a file with a UTF-8 name")?;
    let mut file = tokio::fs::File::open(path).await?;
    let metadata = file.metadata().await?;
    if !metadata.is_file() {
        bail!("Select a regular file");
    }
    let mut hasher = Sha256::new();
    let mut buffer = vec![0; 64 * 1024];
    loop {
        let length = file.read(&mut buffer).await?;
        if length == 0 {
            break;
        }
        hasher.update(&buffer[..length]);
    }
    let hash = hex::encode(hasher.finalize());
    file.seek(std::io::SeekFrom::Start(0)).await?;
    let response = client
        .http
        .put(client.endpoint(&format!("uploads/{instance}/files/{hash}/content"))?)
        .header("Content-Type", "application/octet-stream")
        .header("Content-Length", metadata.len())
        .body(reqwest::Body::wrap_stream(ReaderStream::new(file)))
        .send()
        .await?;
    ServiceClient::check(response).await?;
    Ok(Attachment {
        hash,
        filename: filename.to_owned(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn turn_notices_follow_the_adapter_outcome() {
        let mut receipt: TurnReceipt = serde_json::from_value(json!({
            "request_id": "request",
            "instance_id": "thread",
            "state": "running"
        }))
        .unwrap();
        assert!(receipt.notice().is_none());
        assert!(PendingInput::confirmed(receipt.clone()).is_ok());
        receipt.state = "uncertain".into();
        assert!(PendingInput::confirmed(receipt.clone()).is_err());
        receipt.state = "interrupted".into();
        assert_eq!(receipt.notice().as_deref(), Some("Turn interrupted"));
        receipt.state = "failed".into();
        receipt.error_code = Some("Tool unavailable".into());
        assert_eq!(
            receipt.notice().as_deref(),
            Some("Turn failed · Tool unavailable")
        );
    }
}
