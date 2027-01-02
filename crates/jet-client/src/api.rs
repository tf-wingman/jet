//! Jet service requests over the private local socket.

use anyhow::{Context, Result, bail};
pub use reqwest::Method;
use reqwest::{Client, Response};
use serde::{Deserialize, de::DeserializeOwned};
use serde_json::Value;
use std::fmt;
use std::time::Duration;
use url::Url;
use uuid::Uuid;

#[derive(Clone)]
pub enum ThreadSelection {
    Saved(Uuid),
    Source { target: Uuid, thread: String },
}

impl ThreadSelection {
    pub fn from_arguments(target: Option<Uuid>, thread: Option<String>) -> Result<Option<Self>> {
        match (target, thread) {
            (Some(target), Some(thread)) if !thread.is_empty() => {
                Ok(Some(Self::Source { target, thread }))
            }
            (Some(_), _) => bail!("Specify the provider thread ID with --thread"),
            (None, Some(thread)) => Ok(Some(Self::Saved(
                thread
                    .parse()
                    .context("A native thread ID requires --target")?,
            ))),
            (None, None) => Ok(None),
        }
    }

    pub fn path(&self) -> String {
        match self {
            Self::Saved(id) => format!("instances/{id}"),
            Self::Source { target, thread } => {
                let query = url::form_urlencoded::Serializer::new(String::new())
                    .append_pair("target_id", &target.to_string())
                    .append_pair("thread_id", thread)
                    .finish();
                format!("thread-reference?{query}")
            }
        }
    }
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
pub struct Reference {
    pub id: String,
    pub label: Option<String>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Meta {
    pub service: String,
    pub deployment: Reference,
    pub api_major: u32,
    pub server_time: String,
    pub capabilities: Vec<String>,
    pub connectors: Vec<crate::ssh::Connector>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Page<T> {
    pub items: Vec<T>,
    pub next_cursor: Option<String>,
    pub as_of: String,
    pub snapshot: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct FieldError {
    pub path: String,
    pub reason: String,
}

#[derive(Debug, Deserialize)]
pub struct ApiFailure {
    #[serde(default)]
    pub code: String,
    pub message: String,
    #[serde(default)]
    pub fields: Vec<FieldError>,
    #[serde(default)]
    pub blockers: Vec<Value>,
    pub current_revision: Option<u64>,
    #[serde(default)]
    pub retryable: bool,
    #[serde(skip)]
    pub status: u16,
}

impl fmt::Display for ApiFailure {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(formatter, "{} (HTTP {})", self.message, self.status)
    }
}

impl std::error::Error for ApiFailure {}

pub fn retryable_read(error: &anyhow::Error) -> bool {
    error
        .downcast_ref::<ApiFailure>()
        .is_some_and(|e| e.retryable || e.status >= 500)
        || error.downcast_ref::<reqwest::Error>().is_some_and(|e| {
            e.is_timeout() || e.is_connect() || e.is_body() || (e.is_request() && !e.is_builder())
        })
}

pub struct Versioned<T> {
    pub data: T,
    pub etag: Option<String>,
}

#[derive(Clone, Copy)]
pub enum Panel {
    Tools,
    Terminal(Uuid),
}

impl Panel {
    fn path(self) -> String {
        match self {
            Self::Tools => "login?panel=tools".to_owned(),
            Self::Terminal(id) => format!("login?panel=terminal&instance_id={id}"),
        }
    }
}

fn validate_login(value: &str) -> Result<Url> {
    let url = Url::parse(value).context("Invalid panel login address")?;
    let key = url.query().and_then(|query| query.strip_prefix("key="));
    if url.scheme() != "http"
        || url.host_str() != Some("127.0.0.1")
        || url.port() == Some(0)
        || !url.username().is_empty()
        || url.password().is_some()
        || url.path() != "/login"
        || url.fragment().is_some()
        || !key.is_some_and(|key| {
            !key.is_empty()
                && key
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
        })
    {
        bail!("Expected a single-use login on the local Jet service");
    }
    Ok(url)
}

#[derive(Clone)]
pub struct ServiceClient {
    pub base: Url,
    pub http: Client,
}

impl ServiceClient {
    #[cfg(unix)]
    pub fn local() -> Result<Self> {
        Self::local_with_timeout(30)
    }

    #[cfg(unix)]
    pub(crate) fn local_with_timeout(seconds: u64) -> Result<Self> {
        Self::local_with_base("http://localhost/native/v1/", seconds)
    }

    #[cfg(unix)]
    pub fn local_api() -> Result<Self> {
        Self::local_with_base("http://localhost/api/v1/", 30)
    }

    #[cfg(unix)]
    fn local_with_base(base: &str, seconds: u64) -> Result<Self> {
        let socket = local_socket()?;
        let http = Client::builder()
            .unix_socket(socket)
            .connect_timeout(Duration::from_secs(5))
            .read_timeout(Duration::from_secs(seconds))
            .redirect(reqwest::redirect::Policy::none())
            .build()?;
        Ok(Self {
            base: Url::parse(base)?,
            http,
        })
    }

    pub fn workspace_api(&self) -> Result<Self> {
        Ok(Self {
            base: self.base.join("/api/v1/")?,
            http: self.http.clone(),
        })
    }

    /// Obtain a single-use address over the private socket. Never log or persist it.
    pub async fn panel_login(&self, panel: Panel) -> Result<Url> {
        #[derive(Deserialize)]
        struct Login {
            url: String,
        }
        let endpoint = self.workspace_api()?.endpoint(&panel.path())?;
        let response = Self::check(self.http.post(endpoint).send().await?).await?;
        let login: Login = response
            .json()
            .await
            .context("Invalid panel login response")?;
        validate_login(&login.url)
    }

    pub fn endpoint(&self, path: &str) -> Result<Url> {
        let target = self.base.join(path.trim_start_matches('/'))?;
        if target.origin() != self.base.origin() {
            bail!("API operations must target the selected service");
        }
        Ok(target)
    }

    pub async fn connect(&self) -> Result<Meta> {
        #[cfg(unix)]
        match self.metadata().await {
            Err(error) if crate::startup::unavailable(&error) => {
                if std::env::var_os("JET_SOCKET").is_some() {
                    bail!(
                        "Cannot reach Jet at {}. Check JET_SOCKET.",
                        local_socket()?.display()
                    );
                }
                crate::startup::start(self).await
            }
            result => result,
        }
        #[cfg(not(unix))]
        self.metadata().await
    }

    pub(crate) async fn metadata(&self) -> Result<Meta> {
        let meta: Meta = self.get("meta").await?;
        if meta.service != "jet" || meta.api_major != 1 {
            bail!(
                "Expected Jet API 1, reported {} API {}",
                meta.service,
                meta.api_major
            );
        }
        Ok(meta)
    }

    pub async fn response(&self, path: &str) -> Result<Response> {
        Self::check(self.http.get(self.endpoint(path)?).send().await?).await
    }

    pub async fn get<T: DeserializeOwned>(&self, path: &str) -> Result<T> {
        Ok(self.read(path).await?.data)
    }

    pub async fn read<T: DeserializeOwned>(&self, path: &str) -> Result<Versioned<T>> {
        let response = self.response(path).await?;
        let etag = response
            .headers()
            .get("etag")
            .and_then(|value| value.to_str().ok())
            .map(str::to_owned);
        Ok(Versioned {
            data: response.json().await.context("Invalid service response")?,
            etag,
        })
    }

    pub async fn command<T: DeserializeOwned>(
        &self,
        method: Method,
        path: &str,
        body: &Value,
        key: &str,
        etag: Option<&str>,
    ) -> Result<T> {
        let mut request = self
            .http
            .request(method, self.endpoint(path)?)
            .header("Idempotency-Key", key)
            .json(body);
        if let Some(etag) = etag {
            request = request.header("If-Match", etag);
        }
        let response = Self::check(request.send().await?).await?;
        response
            .json()
            .await
            .context("Invalid service command response")
    }

    pub(crate) async fn check(response: Response) -> Result<Response> {
        if response.status().is_success() {
            return Ok(response);
        }
        let status = response.status().as_u16();
        let mut error = response
            .json::<ApiFailure>()
            .await
            .unwrap_or_else(|_| ApiFailure {
                status,
                code: "http_error".into(),
                message: format!("Service returned HTTP {status}"),
                fields: vec![],
                blockers: vec![],
                current_revision: None,
                retryable: status >= 500,
            });
        error.status = status;
        Err(error.into())
    }
}

#[cfg(unix)]
pub fn local_socket() -> Result<std::path::PathBuf> {
    if let Some(path) = std::env::var_os("JET_SOCKET") {
        return Ok(path.into());
    }
    let runtime_dir = std::env::var_os("XDG_RUNTIME_DIR")
        .map(std::path::PathBuf::from)
        .or_else(|| {
            state_directory(
                std::env::var_os("XDG_STATE_HOME").map(Into::into),
                dirs::home_dir(),
            )
            .map(|path| path.join("jet"))
        })
        .context("Cannot determine the Jet runtime directory")?;
    Ok(runtime_dir.join("jet/service.sock"))
}

fn state_directory(
    override_path: Option<std::path::PathBuf>,
    home: Option<std::path::PathBuf>,
) -> Option<std::path::PathBuf> {
    override_path.or_else(|| home.map(|path| path.join(".local/state")))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn state_directory_matches_the_service_on_linux_and_macos() {
        use std::path::PathBuf;

        assert_eq!(
            state_directory(None, Some(PathBuf::from("/Users/example"))),
            Some(PathBuf::from("/Users/example/.local/state"))
        );
        assert_eq!(
            state_directory(Some(PathBuf::from("/custom/state")), None),
            Some(PathBuf::from("/custom/state"))
        );
        assert_eq!(state_directory(None, None), None);
    }

    #[test]
    fn desktop_login_is_bound_to_a_fixed_panel_and_loopback() {
        let id = Uuid::new_v4();
        assert_eq!(Panel::Tools.path(), "login?panel=tools");
        assert_eq!(
            Panel::Terminal(id).path(),
            format!("login?panel=terminal&instance_id={id}")
        );
        assert!(validate_login("http://127.0.0.1:7777/login?key=a-1_B").is_ok());
        for value in [
            "http://127.0.0.1@other.example/login?key=x",
            "http://other.example@127.0.0.1/login?key=x",
            "http://127.0.0.1:7777/login?key=x&next=/",
            "http://127.0.0.1:7777/login?key=",
            "http://127.0.0.1:7777/login?key=x#secret",
            "file:///login?key=x",
            "http://127.0.0.1:7777/other?key=x",
        ] {
            assert!(validate_login(value).is_err());
        }
    }

    #[test]
    fn thread_references_encode_opaque_tool_ids() {
        let target = Uuid::new_v4();
        let selection = ThreadSelection::from_arguments(Some(target), Some("branch/x?&=+".into()))
            .unwrap()
            .unwrap();
        assert_eq!(
            selection.path(),
            format!("thread-reference?target_id={target}&thread_id=branch%2Fx%3F%26%3D%2B")
        );
        assert!(ThreadSelection::from_arguments(None, Some("opaque".into())).is_err());
        assert!(ThreadSelection::from_arguments(Some(target), None).is_err());
    }

    #[test]
    fn requests_stay_on_the_local_service() {
        let client = ServiceClient::local().unwrap();
        assert_eq!(
            client.endpoint("instances").unwrap().path(),
            "/native/v1/instances"
        );
        assert!(client.endpoint("https://other.example/").is_err());
    }
}
