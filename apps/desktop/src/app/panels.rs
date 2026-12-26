use super::*;
use jet_client::api::Panel;
use url::Url;
use webkit6::prelude::*;

impl Desktop {
    pub(super) fn open_tools(self: &Rc<Self>) {
        let body = gtk::Box::new(gtk::Orientation::Vertical, 0);
        let window = gtk::Window::builder()
            .title("Jet Tools")
            .transient_for(&self.window)
            .modal(true)
            .default_width(960)
            .default_height(700)
            .child(&body)
            .build();
        window.set_titlebar(Some(&gtk::HeaderBar::new()));
        self.load_panel(&body, Panel::Tools, |app| &app.tools_request);
        window.present();
    }

    pub(super) fn load_panel(
        self: &Rc<Self>,
        body: &gtk::Box,
        panel: Panel,
        request: fn(&Self) -> &Request,
    ) {
        let Some(client) = self.client.borrow().clone() else {
            body.append(&text("Connect to Jet to open this panel."));
            return;
        };
        let spinner = gtk::Spinner::builder()
            .spinning(true)
            .vexpand(true)
            .focusable(true)
            .build();
        body.append(&spinner);
        spinner.grab_focus();
        let body = body.downgrade();
        self.start(
            request,
            async move { client.panel_login(panel).await },
            move |_, result| {
                let Some(body) = body.upgrade() else { return };
                let focus = body.is_visible() && spinner.is_focus();
                clear(&body);
                match result {
                    Ok(login) => {
                        let view = panel_view(&login);
                        body.append(&view);
                        if focus {
                            view.grab_focus();
                        }
                        view.load_uri(login.as_str());
                    }
                    Err(error) => {
                        let note = text(&error.to_string());
                        note.set_margin_start(16);
                        note.set_margin_top(16);
                        body.append(&note);
                    }
                }
            },
        );
    }
}

fn allowed(login: &Url, target: &Url) -> bool {
    target.origin() == login.origin()
        && target.username().is_empty()
        && target.password().is_none()
        && (target == login
            || target.path() == "/panels/tools"
            || target.path().starts_with("/panels/terminal/"))
}

fn panel_view(login: &Url) -> webkit6::WebView {
    let session = webkit6::NetworkSession::new_ephemeral();
    session.set_proxy_settings(webkit6::NetworkProxyMode::NoProxy, None);
    let port = login.port_or_known_default().unwrap_or(80);
    let view = webkit6::WebView::builder()
        .network_session(&session)
        .default_content_security_policy(format!(
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; \
            img-src 'self' data:; connect-src 'self' ws://127.0.0.1:{port}; frame-src 'none'; \
            object-src 'none'; base-uri 'none'; form-action 'none'"
        ))
        .hexpand(true)
        .vexpand(true)
        .build();
    view.connect_context_menu(|_, _, _| true);
    let login = login.clone();
    restrict_navigation(&view, move |target| allowed(&login, target));
    view
}

pub(super) fn restrict_navigation(view: &webkit6::WebView, allow: impl Fn(&Url) -> bool + 'static) {
    view.connect_permission_request(|_, request| {
        request.deny();
        true
    });
    view.connect_decide_policy(move |_, decision, kind| {
        use webkit6::PolicyDecisionType::*;
        let request = match kind {
            NavigationAction => decision
                .downcast_ref::<webkit6::NavigationPolicyDecision>()
                .and_then(|d| d.navigation_action())
                .and_then(|a| a.request()),
            Response => decision
                .downcast_ref::<webkit6::ResponsePolicyDecision>()
                .filter(|d| d.is_mime_type_supported())
                .and_then(|d| d.request()),
            _ => None,
        };
        let permit = request
            .and_then(|request| request.uri())
            .and_then(|uri| Url::parse(&uri).ok())
            .is_some_and(|target| allow(&target));
        if !permit {
            decision.ignore();
        }
        !permit
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn panels_only_navigate_within_the_jet_origin() {
        let login = Url::parse("http://127.0.0.1:7700/login?key=single").unwrap();
        for path in [
            "/login?key=single",
            "/panels/tools",
            "/panels/terminal/id/thread",
        ] {
            assert!(allowed(&login, &login.join(path).unwrap()));
        }
        for path in [
            "/login?key=other",
            "/api/v1/tools",
            "/",
            "file:///etc/",
            "http://127.0.0.1:7701/panels/tools",
            "https://example.com/panels/tools",
        ] {
            assert!(!allowed(&login, &login.join(path).unwrap()));
        }
    }

    #[gtk::test]
    #[ignore = "requires GTK and WebKit"]
    fn follows_the_login_redirect_but_rejects_other_navigations() {
        use std::io::{BufRead, BufReader, Write};
        let listener = std::net::TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let login = Url::parse(&format!(
            "http://{}/login?key=single",
            listener.local_addr().unwrap()
        ))
        .unwrap();
        let server = std::thread::spawn(move || {
            for (path, reply) in [
                (
                    "/login?key=single",
                    "303 See Other\r\nLocation: /panels/tools\r\nSet-Cookie: jet=test; HttpOnly; SameSite=Strict\r\n\r\n",
                ),
                (
                    "/panels/tools",
                    "200 OK\r\nContent-Type: text/html\r\n\r\n<script>window.inlineRan=true</script><script src='/assets/panel.js'></script>",
                ),
                (
                    "/assets/panel.js",
                    "200 OK\r\nContent-Type: text/javascript\r\n\r\ndocument.title=window.inlineRan?'Unsafe':'Tools';location.href='/other'",
                ),
            ] {
                let (mut stream, _) = listener.accept().unwrap();
                let lines: Vec<_> = BufReader::new(&stream)
                    .lines()
                    .map_while(std::io::Result::ok)
                    .take_while(|s| !s.is_empty())
                    .collect();
                assert!(lines[0].starts_with(&format!("GET {path} ")));
                if path == "/panels/tools" {
                    assert!(
                        lines
                            .iter()
                            .any(|s| s.eq_ignore_ascii_case("Cookie: jet=test"))
                    );
                }
                write!(stream, "HTTP/1.1 {reply}").unwrap();
            }
        });
        let view = panel_view(&login);
        view.load_uri(login.as_str());
        let context = gtk::glib::MainContext::default();
        let start = std::time::Instant::now();
        while (view.is_loading() || view.title().is_none()) && start.elapsed().as_secs() < 8 {
            context.iteration(false);
            std::thread::sleep(std::time::Duration::from_millis(5));
        }
        assert_eq!(view.title().as_deref(), Some("Tools"));
        assert_eq!(
            view.uri().unwrap(),
            login.join("/panels/tools").unwrap().as_str()
        );
        server.join().unwrap();
    }

    #[gtk::test]
    #[ignore = "requires GTK and WebKit"]
    fn panels_have_ephemeral_storage() {
        adw::init().unwrap();
        let login = Url::parse("http://127.0.0.1:7700/login?key=single").unwrap();
        let view = panel_view(&login);
        assert!(view.network_session().unwrap().is_ephemeral());
        assert!(
            view.default_content_security_policy()
                .unwrap()
                .contains("ws://127.0.0.1:7700")
        );
    }
}
