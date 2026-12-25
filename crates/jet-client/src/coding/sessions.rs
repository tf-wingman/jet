//! Session pairing and access via the per-user Jet service.
use super::{ConnectionOption, Items};
use crate::{
    api::{Method, ServiceClient},
    ssh::VerifiedHost,
};
use anyhow::{Result, ensure};
use serde::Deserialize;
use serde_json::json;
use uuid::Uuid;

#[derive(Deserialize)]
pub struct Device {
    pub id: String,
    pub name: String,
}

#[derive(Deserialize, Default)]
pub struct Access {
    pub devices: Vec<Device>,
    pub online: Vec<String>,
    pub pending: Option<String>,
}

// Pairing codes should never appear in a debug log.
#[derive(Deserialize)]
pub struct Invitation {
    pub code: String,
    pub device: String,
    pub expires_in: u64,
}

pub async fn list(client: &ServiceClient) -> Result<Vec<ConnectionOption>> {
    Ok(client
        .workspace_api()?
        .get::<Items<ConnectionOption>>("targets")
        .await?
        .items)
}

fn alias(text: &str) -> Option<&str> {
    let value = text.trim();
    (!value.is_empty()).then_some(value)
}

pub fn server_list(text: &str) -> Vec<&str> {
    text.split(|c: char| c.is_whitespace() || c == ',')
        .filter(|v| !v.is_empty())
        .collect()
}

pub async fn pair(
    client: &ServiceClient,
    code: &str,
    name: &str,
    ssh: &str,
) -> Result<VerifiedHost> {
    ensure!(
        !code.trim().is_empty(),
        "Paste the pairing code from the session host."
    );
    ensure!(!name.trim().is_empty(), "Name this device.");
    client
        .workspace_api()?
        .command(
            Method::POST,
            "pair",
            &json!({"code": code.trim(), "name": name.trim(), "ssh_alias": alias(ssh)}),
            &Uuid::new_v4().to_string(),
            None,
        )
        .await
}

pub async fn access(client: &ServiceClient, id: &str) -> Result<Access> {
    let id = Uuid::parse_str(id)?;
    client
        .workspace_api()?
        .get(&format!("targets/{id}/access"))
        .await
}

pub async fn invite(client: &ServiceClient, id: &str, servers: &str) -> Result<Invitation> {
    let id = Uuid::parse_str(id)?;
    client
        .workspace_api()?
        .command(
            Method::POST,
            &format!("targets/{id}/invite"),
            &json!({"servers": server_list(servers)}),
            &Uuid::new_v4().to_string(),
            None,
        )
        .await
}

pub async fn save_routes(
    client: &ServiceClient,
    id: &str,
    servers: &str,
    ssh: &str,
) -> Result<ConnectionOption> {
    let id = Uuid::parse_str(id)?;
    client
        .workspace_api()?
        .command(
            Method::PUT,
            &format!("targets/{id}/routes"),
            &json!({"servers": server_list(servers), "ssh_alias": alias(ssh)}),
            &Uuid::new_v4().to_string(),
            None,
        )
        .await
}

pub async fn revoke(client: &ServiceClient, id: &str, device: &str) -> Result<()> {
    let id = Uuid::parse_str(id)?;
    let device = Uuid::parse_str(device)?;
    let api = client.workspace_api()?;
    let url = api.endpoint(&format!("targets/{id}/devices/{device}"))?;
    ServiceClient::check(api.http.delete(url).send().await?).await?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn session_name_preserves_agent_and_current_route() {
        let mut session: ConnectionOption = serde_json::from_value(json!({
            "id":"test", "label":"Home", "account":"dev", "hostname":"station",
            "transport":"paired", "active_route":"https://relay.example.org",
            "connector":{"id":"opencode", "name":"OpenCode", "password_required":true}
        }))
        .unwrap();
        assert_eq!(session.name(), "dev@station:OpenCode · Jet Server");
        session.active_route = Some("local".into());
        assert_eq!(session.name(), "dev@station:OpenCode · Local");
        session.active_route = None;
        assert_eq!(session.name(), "dev@station:OpenCode · Offline");
        session.transport = "ssh".into();
        assert_eq!(session.name(), "dev@station:OpenCode · SSH");
    }

    #[test]
    fn routes_keep_order_and_allow_removing_optional_paths() {
        assert_eq!(
            server_list(" https://a, https://b\nhttps://c "),
            ["https://a", "https://b", "https://c"]
        );
        assert!(server_list(" , ").is_empty());
        assert_eq!(alias("  "), None);
        assert_eq!(alias(" dev@station "), Some("dev@station"));
    }
}
