use super::*;
use url::Url;
use webkit6::prelude::WebViewExt;

fn web_page(url: &Url) -> bool {
    matches!(url.scheme(), "http" | "https")
        && url.has_host()
        && url.username().is_empty()
        && url.password().is_none()
}

fn address(text: &str) -> Option<Url> {
    let text = text.trim();
    if text.is_empty() || text.starts_with('/') || text.contains(['\\', '\r', '\n', '\t']) {
        return None;
    }
    let url = if text.contains("://") {
        Url::parse(text).ok()?
    } else {
        let mut url = Url::parse(&format!("https://{text}")).ok()?;
        if matches!(url.host_str(), Some("localhost" | "127.0.0.1" | "[::1]")) {
            url.set_scheme("http").ok()?;
        }
        url
    };
    web_page(&url).then_some(url)
}

pub(super) struct Browser {
    pub widget: gtk::Box,
    pub entry: gtk::Entry,
    pub close: gtk::Button,
}

impl Browser {
    pub fn new() -> Self {
        let widget = gtk::Box::new(gtk::Orientation::Vertical, 0);
        widget.add_css_class("file-preview");
        let toolbar = gtk::Box::new(gtk::Orientation::Horizontal, 4);
        toolbar.add_css_class("session-header");
        let entry = gtk::Entry::builder()
            .hexpand(true)
            .placeholder_text("Web address")
            .input_purpose(gtk::InputPurpose::Url)
            .primary_icon_name("web-browser-symbolic")
            .build();
        entry.update_property(&[gtk::accessible::Property::Label("Web address")]);
        let close = inbox::icon_button("window-close-symbolic", "Close browser");
        toolbar.append(&entry);
        toolbar.append(&close);
        widget.append(&toolbar);
        let note = text(
            "Enter a web address or a local server such as localhost:3000. Closing the browser clears this session.",
        );
        note.set_margin_top(12);
        note.set_margin_bottom(12);
        note.set_margin_start(16);
        note.set_margin_end(16);
        note.add_css_class("muted");
        widget.append(&note);

        // A browsing session never shares Jet cookies or a managed Chrome lane.
        let view = webkit6::WebView::builder()
            .network_session(&webkit6::NetworkSession::new_ephemeral())
            .vexpand(true)
            .visible(false)
            .build();
        panels::restrict_navigation(&view, web_page);
        widget.append(&view);
        let page = view.downgrade();
        let message = note.clone();
        entry.connect_activate(move |entry| {
            let Some(page) = page.upgrade() else { return };
            if let Some(url) = address(&entry.text()) {
                message.set_visible(false);
                page.set_visible(true);
                page.load_uri(url.as_str());
                page.grab_focus();
            } else {
                message.set_text("Enter an HTTP or HTTPS address without credentials.");
                message.set_visible(true);
            }
        });
        let field = entry.downgrade();
        view.connect_uri_notify(move |view| {
            if let (Some(field), Some(uri)) = (field.upgrade(), view.uri())
                && Url::parse(&uri).is_ok_and(|url| web_page(&url))
            {
                field.set_text(&uri);
                field.set_position(0);
            }
        });
        view.connect_load_failed(move |_, _, _, error| {
            if !error.matches(webkit6::NetworkError::Cancelled) {
                note.set_text("Could not open this page. Check the address and your connection.");
                note.set_visible(true);
            }
            true
        });
        Self {
            widget,
            entry,
            close,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[gtk::test]
    #[ignore = "requires GTK and WebKit"]
    fn browser_runs_site_scripts_in_a_separate_session() {
        adw::init().unwrap();
        let browser = Browser::new();
        let view = browser
            .widget
            .last_child()
            .and_downcast::<webkit6::WebView>()
            .unwrap();
        assert!(view.network_session().unwrap().is_ephemeral());
        browser.entry.set_text("file:///example");
        browser.entry.emit_activate();
        assert!(!view.get_visible());
        view.load_html(
            "<script>document.title = 'Interactive'</script>",
            Some("https://example.com/"),
        );
        let context = gtk::glib::MainContext::default();
        let start = std::time::Instant::now();
        while (view.is_loading() || view.title().is_none()) && start.elapsed().as_secs() < 8 {
            context.iteration(false);
            std::thread::sleep(std::time::Duration::from_millis(5));
        }
        assert_eq!(view.title().as_deref(), Some("Interactive"));
        assert_eq!(browser.entry.text(), "https://example.com/");
    }

    #[test]
    fn local_addresses_and_https_sites_are_supported() {
        for (input, expected) in [
            (" localhost:3000/app ", "http://localhost:3000/app"),
            ("127.0.0.1:8080", "http://127.0.0.1:8080/"),
            ("[::1]:5173", "http://[::1]:5173/"),
            ("example.com/docs", "https://example.com/docs"),
            ("https://localhost/a", "https://localhost/a"),
        ] {
            assert_eq!(address(input).unwrap().as_str(), expected);
        }
        for input in [
            "",
            "/tmp/app",
            "file:///tmp/test",
            "javascript:alert(1)",
            "data:text/html,hello",
            "https://user:pass@example.org/",
            "about:blank",
            "ssh://host",
        ] {
            assert!(address(input).is_none(), "{input}");
        }
    }
}
