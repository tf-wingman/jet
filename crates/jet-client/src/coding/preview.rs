//! Read-only files are resolved by the service on the active thread's host.
use super::{ServiceClient, highlight::Ink};
use anyhow::Result;
use regex::Regex;
use serde::Deserialize;
use std::sync::LazyLock;

#[derive(Debug, Deserialize)]
pub struct File {
    pub path: String,
    pub language: String,
    pub kind: Kind,
    pub tokens: Vec<(Option<Ink>, String)>,
    pub html: Option<String>,
    pub reader: Option<String>,
}

#[derive(Debug, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum Kind {
    Code,
    Markdown,
    Html,
}

impl File {
    pub async fn load(client: &ServiceClient, instance: &str, path: &str) -> Result<Self> {
        let query = url::form_urlencoded::Serializer::new(String::new())
            .append_pair("path", path)
            .finish();
        client
            .get(&format!("instances/{instance}/preview?{query}"))
            .await
    }

    pub fn source(&self) -> String {
        self.tokens.iter().map(|(_, s)| s.as_str()).collect()
    }
}

pub fn link(href: &str) -> Option<String> {
    static LINE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r":[0-9]+(:[0-9]+)?$").unwrap());
    let name = href.strip_prefix("file://").unwrap_or(href);
    let path = LINE.replace(name.split(['#', '?']).next()?, "");
    if path.is_empty() || path.ends_with('/') || path.starts_with("//") || path.contains(':') {
        return None;
    }
    percent_encoding::percent_decode_str(&path)
        .decode_utf8()
        .ok()
        .map(|value| value.into_owned())
}

pub fn inline(value: &str, paths: &[String]) -> Option<String> {
    if paths.iter().any(|p| p == value) {
        return Some(value.into());
    }
    let path = link(value)?;
    static FILE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"^(?:[a-zA-Z0-9@./_-]+/)?(?:[a-zA-Z0-9_.-]+\.[a-zA-Z][a-zA-Z0-9_-]*|Dockerfile|Makefile|LICENSE|README|\.gitignore)$").unwrap()
    });
    FILE.is_match(&path).then_some(path)
}

pub fn mentions(text: &str) -> impl Iterator<Item = &str> {
    static FILE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r#"(?i-u)(?:^|[\s("'\[])([a-z0-9@./_-]+\.(?:mdx?|markdown|html?|css|s[ac]ss|vue|svelte|[cm]?[jt]sx?|jsonc?|yaml|yml|rs|pyi?|jl|r|zig|pl|prolog|go|rb|php|java|kt|swift|c|h|cpp|hpp|cc|cs|dart|lua|sql|toml|xml|sh|bash|txt|lock|ini|conf|exs?|scala|hs|ipynb|proto|graphql|csv|diff|patch)\b)"#).unwrap()
    });
    FILE.captures_iter(text).map(|m| m.get(1).unwrap().as_str())
}

pub fn file_uri(path: &str) -> String {
    format!("jet-file:{}", hex::encode(path))
}

pub fn from_uri(uri: &str) -> Option<String> {
    String::from_utf8(hex::decode(uri.strip_prefix("jet-file:")?).ok()?).ok()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn local_links_and_mentions() {
        assert_eq!(
            link("file:///tmp/a%20b.md#L7").as_deref(),
            Some("/tmp/a b.md")
        );
        assert_eq!(link("src/a+b&r.rs:3:2").as_deref(), Some("src/a+b&r.rs"));
        assert_eq!(link("https://example.org/index.html"), None);
        assert_eq!(inline("some command.sh", &[]), None);
        assert_eq!(inline("src/plot.R:2", &[]).as_deref(), Some("src/plot.R"));
        assert_eq!(
            mentions("Edit src/file.jl, b.ZIG and (test.pl).").collect::<Vec<_>>(),
            ["src/file.jl", "b.ZIG", "test.pl"]
        );
        assert_eq!(from_uri(&file_uri("a \"&<.md")).unwrap(), "a \"&<.md");
    }

    #[test]
    fn reconstruct_source_from_service_colors() {
        let file: File = serde_json::from_str(
            r#"{"path":"app.r","kind":"code","language":"R","tokens":[["function","c"],[null,"(2)\n"]]}"#
        ).unwrap();
        assert_eq!(file.tokens[0].0, Some(Ink::Function));
        assert_eq!(file.source(), "c(2)\n");
    }
}
