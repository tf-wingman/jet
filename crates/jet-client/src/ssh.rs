//! Local and SSH connection setup shared by the native Jet clients.

use crate::api::ServiceClient;
use anyhow::{Result, bail};
use serde::{Deserialize, Serialize};
use std::path::PathBuf;

#[derive(Clone, Debug, Deserialize)]
pub struct Connector {
    pub id: String,
    pub name: String,
    pub default_port: Option<u16>,
    pub password_required: bool,
}

#[derive(Serialize)]
pub struct SshConnection {
    pub label: String,
    pub alias: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    transport: Option<&'static str>,
    pub provider: String,
    pub port: Option<u16>,
    pub password_file: Option<PathBuf>,
}

#[derive(Deserialize)]
pub struct VerifiedHost {
    pub id: String,
    pub label: String,
    pub account: String,
    pub hostname: String,
    pub version: String,
}

impl SshConnection {
    pub fn local(label: &str, connector: &Connector, port: &str, secret: &str) -> Result<Self> {
        let label = if label.trim().is_empty() {
            "Local"
        } else {
            label
        };
        let mut settings = Self::from_fields(label, "localhost", connector, port, secret)?;
        settings.transport = Some("local");
        Ok(settings)
    }

    pub fn from_fields(
        label: &str,
        alias: &str,
        connector: &Connector,
        port: &str,
        secret: &str,
    ) -> Result<Self> {
        let label = if label.trim().is_empty() {
            alias
        } else {
            label
        };
        if alias.trim().is_empty() {
            bail!("Enter an SSH alias.");
        }
        let password_file = if connector.password_required {
            if secret.trim().is_empty() {
                bail!("Enter the local {} password file.", connector.name);
            }
            Some(PathBuf::from(secret.trim()))
        } else {
            None
        };
        let port = match connector.default_port {
            Some(_) if !port.trim().is_empty() => {
                Some(port.trim().parse::<std::num::NonZeroU16>()?.get())
            }
            default => default,
        };
        Ok(Self {
            label: label.trim().into(),
            alias: alias.trim().into(),
            transport: None,
            provider: connector.id.clone(),
            port,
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn connection_fields_follow_the_selected_connector() {
        let mut tool = Connector {
            id: "example".into(),
            name: "Example".into(),
            default_port: Some(12345),
            password_required: true,
        };
        let build = |tool: &Connector, port: &str, secret: &str| {
            SshConnection::from_fields("", "host", tool, port, secret)
        };
        assert!(build(&tool, "", "").is_err());
        assert!(build(&tool, "0", "password").is_err());
        let connection = build(&tool, "", "password").unwrap();
        assert_eq!(connection.provider, "example");
        assert_eq!(connection.port, Some(12345));
        assert_eq!(connection.password_file, Some("password".into()));
        tool.default_port = None;
        tool.password_required = false;
        let connection = build(&tool, "12345", "password").unwrap();
        assert_eq!(connection.port, None);
        assert_eq!(connection.password_file, None);
        assert!(
            serde_json::to_value(&connection)
                .unwrap()
                .get("transport")
                .is_none()
        );
        let local = SshConnection::local("", &tool, "", "").unwrap();
        assert_eq!(local.label, "Local");
        assert_eq!(serde_json::to_value(local).unwrap()["transport"], "local");
    }
}
