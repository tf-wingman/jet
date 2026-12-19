//! Hangar records displayed in the fleet and Conversation views.

use jet_client::{api::Reference, coding::transcript::Transcript};
use serde::Deserialize;

#[derive(Clone, Deserialize)]
pub struct Instance {
    pub id: String,
    pub label: String,
    pub node: Reference,
    pub group: Reference,
    pub template: Option<Reference>,
    pub workspace: String,
    pub connector: String,
    pub model: String,
    #[serde(default)]
    pub effort: String,
    pub status: String,
    #[serde(default)]
    pub waiting_for_decision: bool,
    pub reachability: String,
    pub conversation_id: Option<String>,
    pub cluster_url: Option<String>,
}

pub fn label(reference: &Reference) -> &str {
    reference.label.as_deref().unwrap_or(&reference.id)
}

pub type Conversation = Transcript;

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

pub use jet_client::coding::model_name;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn page_path_retains_the_lifecycle_and_encodes_the_server_cursor() {
        assert_eq!(
            page_path("instances", Some("ended"), Some("a+/=?")),
            "instances?limit=50&lifecycle=ended&cursor=a%2B%2F%3D%3F"
        );
    }
}
