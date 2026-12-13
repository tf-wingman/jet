//! SSH connection setup shared by the native Air Command clients.

use crate::api::ServiceClient;
use anyhow::{Result, bail};
use serde::{Deserialize, Serialize};
use std::path::PathBuf;

#[derive(Serialize)]
pub struct SshConnection {
    pub label: String,
    pub alias: String,
    pub provider: String,
    pub port: u16,
    pub password_file: Option<PathBuf>,
}

#[derive(Deserialize)]
pub struct VerifiedHost {
    pub label: String,
    pub account: String,
    pub hostname: String,
    pub version: String,
}

impl SshConnection {
    pub fn from_fields(
        label: &str,
        alias: &str,
        provider: &str,
        port: &str,
        secret: &str,
    ) -> Result<Self> {
        let label = if label.trim().is_empty() {
            alias
        } else {
            label
        };
        let provider = provider.trim().to_ascii_lowercase();
        if alias.trim().is_empty() || !matches!(provider.as_str(), "codex" | "opencode") {
            bail!("Enter an SSH alias and choose Codex or OpenCode.");
        }
        let password_file = (!secret.trim().is_empty()).then(|| PathBuf::from(secret.trim()));
        if provider == "opencode" && password_file.is_none() {
            bail!("Enter the local OpenCode password file.");
        }
        Ok(Self {
            label: label.trim().into(),
            alias: alias.trim().into(),
            provider,
            port: if port.trim().is_empty() {
                49374
            } else {
                port.trim().parse()?
            },
            password_file,
        })
    }

    #[cfg(unix)]
    pub async fn save(&self) -> Result<VerifiedHost> {
        let service = ServiceClient::local_api()?;
        let response = service
            .http
            .post(service.endpoint("targets")?)
            .json(&self)
            .send()
            .await?;
        Ok(ServiceClient::check(response).await?.json().await?)
    }
}
