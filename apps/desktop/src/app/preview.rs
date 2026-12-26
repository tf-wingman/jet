use super::*;
use jet_client::coding::preview::{File, Kind};
use webkit6::prelude::WebViewExt;

pub(super) type OpenFile = Rc<dyn Fn(String)>;

#[derive(Clone)]
enum Source {
    File(String),
    Git,
}

pub(super) struct Preview {
    pub split: adw::OverlaySplitView,
    pub reopen: gtk::Button,
    pub changes: gtk::Button,
    pub browse: gtk::Button,
    views: gtk::Stack,
    request: Request,
    source: RefCell<Option<Source>>,
    title: gtk::Label,
    folder: gtk::Label,
    body: gtk::Box,
    reload: gtk::Button,
}

impl Preview {
    pub fn new() -> Self {
        let sidebar = gtk::Box::new(gtk::Orientation::Vertical, 0);
        sidebar.add_css_class("file-preview");
        sidebar.add_css_class("timeline");
        let views = gtk::Stack::new();
        views.set_hhomogeneous(false);
        views.set_vhomogeneous(false);
        views.add_named(&sidebar, Some("preview"));
        let split = adw::OverlaySplitView::builder()
            .sidebar_position(gtk::PackType::End)
            .min_sidebar_width(340.)
            .max_sidebar_width(850.)
            .sidebar_width_fraction(0.44)
            .sidebar_width_unit(adw::LengthUnit::Px)
            .sidebar(&views)
            .show_sidebar(false)
            .enable_show_gesture(false)
            .build();
        let header = gtk::Box::new(gtk::Orientation::Horizontal, 6);
        header.add_css_class("session-header");
        header.append(&gtk::Image::from_icon_name("text-x-generic-symbolic"));
        let labels = gtk::Box::new(gtk::Orientation::Vertical, 2);
        labels.set_hexpand(true);
        labels.set_valign(gtk::Align::Center);
        let title = text("");
        title.add_css_class("session-title");
        let folder = text("");
        folder.add_css_class("muted");
        for label in [&title, &folder] {
            label.set_wrap(false);
            label.set_ellipsize(gtk::pango::EllipsizeMode::Middle);
            labels.append(label);
        }
        header.append(&labels);
        let reload = inbox::icon_button("view-refresh-symbolic", "Reload preview");
        header.append(&reload);
        let hide = inbox::icon_button("window-close-symbolic", "Collapse preview (Esc)");
        header.append(&hide);
        let reopen = inbox::icon_button("sidebar-show-right-symbolic", "Reopen preview");
        reopen.set_visible(false);
        let changes = gtk::Button::with_label("Changes");
        changes.add_css_class("flat");
        changes.set_tooltip_text(Some("Review staged and unstaged Git changes"));
        changes.set_visible(false);
        let layout = split.downgrade();
        hide.connect_clicked(move |_| {
            if let Some(layout) = layout.upgrade() {
                layout.set_show_sidebar(false);
            }
        });
        let layout = split.downgrade();
        reopen.connect_clicked(move |_| {
            if let Some(layout) = layout.upgrade() {
                layout.set_show_sidebar(true);
            }
        });
        let browse = inbox::icon_button("web-browser-symbolic", "Toggle browser");
        let toggle = reopen.downgrade();
        let web = browse.downgrade();
        let current = views.downgrade();
        split.connect_show_sidebar_notify(move |layout| {
            let browser = current
                .upgrade()
                .and_then(|views| views.visible_child_name())
                .as_deref()
                == Some("browser");
            if let Some(toggle) = toggle.upgrade() {
                toggle.set_visible(!browser && !layout.shows_sidebar());
            }
            if let Some(web) = web.upgrade() {
                pane_button(&web, browser && layout.shows_sidebar());
            }
        });
        let web = browse.downgrade();
        let layout = split.downgrade();
        views.connect_visible_child_notify(move |views| {
            if let (Some(web), Some(layout)) = (web.upgrade(), layout.upgrade()) {
                pane_button(
                    &web,
                    layout.shows_sidebar()
                        && views.visible_child_name().as_deref() == Some("browser"),
                );
            }
        });
        sidebar.append(&header);
        let body = gtk::Box::new(gtk::Orientation::Vertical, 0);
        body.set_vexpand(true);
        sidebar.append(&body);
        Self {
            split,
            views,
            browse,
            reopen,
            changes,
            request: Request::default(),
            source: RefCell::default(),
            title,
            folder,
            body,
            reload,
        }
    }

    pub fn reset(&self) {
        self.request.cancel();
        self.close_browser();
        self.split.set_show_sidebar(false);
        self.reopen.set_visible(false);
        self.source.take();
        clear(&self.body);
    }

    fn close_browser(&self) {
        if let Some(browser) = self.views.child_by_name("browser") {
            self.views.set_visible_child_name("preview");
            self.views.remove(&browser);
            self.split.set_show_sidebar(false);
            self.reopen.set_visible(self.body.first_child().is_some());
        }
    }

    fn name(&self, path: &str) {
        let (folder, title) = path.rsplit_once('/').unwrap_or(("Workspace", path));
        self.title.set_text(title);
        self.folder.set_text(folder);
        self.title.set_tooltip_text(Some(path));
    }
}

impl Desktop {
    pub(super) fn wire_preview(self: &Rc<Self>) {
        self.on_click(&self.preview.browse, Self::toggle_browser);
        self.on_click(&self.preview.changes, |app| app.load_preview(Source::Git));
        self.on_click(&self.preview.reload, |app| {
            let source = app.preview.source.borrow().clone();
            if let Some(source) = source {
                app.load_preview(source);
            }
        });
        let keys = gtk::EventControllerKey::new();
        let split = self.preview.split.downgrade();
        keys.connect_key_pressed(move |_, key, _, _| {
            if key == gtk::gdk::Key::Escape
                && let Some(split) = split.upgrade()
                && split.shows_sidebar()
            {
                split.set_show_sidebar(false);
                return gtk::glib::Propagation::Stop;
            }
            gtk::glib::Propagation::Proceed
        });
        self.preview.split.add_controller(keys);
    }

    fn toggle_browser(self: &Rc<Self>) {
        let preview = &self.preview;
        if preview.split.shows_sidebar()
            && preview.views.visible_child_name().as_deref() == Some("browser")
        {
            preview.split.set_show_sidebar(false);
            return;
        }
        if preview.views.child_by_name("browser").is_none() {
            let browser = browser::Browser::new();
            self.on_click(&browser.close, |app| app.preview.close_browser());
            preview.views.add_named(&browser.widget, Some("browser"));
            preview.views.set_visible_child(&browser.widget);
            preview.split.set_show_sidebar(true);
            browser.entry.grab_focus();
        } else {
            preview.views.set_visible_child_name("browser");
            preview.split.set_show_sidebar(true);
        }
    }

    pub(super) fn opener(self: &Rc<Self>, base: Option<PathBuf>) -> OpenFile {
        let weak = Rc::downgrade(self);
        Rc::new(move |path| {
            if let Some(app) = weak.upgrade() {
                let path = match &base {
                    Some(dir) => dir.join(&path).to_string_lossy().into_owned(),
                    None => path,
                };
                app.open_file(path);
            }
        })
    }

    pub(super) fn open_file(self: &Rc<Self>, path: String) {
        self.load_preview(Source::File(path));
    }

    pub(super) fn show_side_answer(self: &Rc<Self>, answer: String) {
        let preview = &self.preview;
        preview.views.set_visible_child_name("preview");
        preview.request.cancel();
        preview.source.take();
        preview.reload.set_visible(false);
        preview.name("Side question");
        preview
            .folder
            .set_text("Temporary · Outside thread history");
        clear(&preview.body);
        show(
            &preview.body,
            Rc::new(File::side_answer(answer)),
            self.opener(None),
        );
        preview.split.set_show_sidebar(true);
    }

    fn load_preview(self: &Rc<Self>, source: Source) {
        let (Some(client), Some(id)) = (self.client.borrow().clone(), self.thread_id()) else {
            return;
        };
        let preview = &self.preview;
        preview.views.set_visible_child_name("preview");
        preview.name(match &source {
            Source::File(path) => path,
            Source::Git => "Git changes",
        });
        preview.source.replace(Some(source.clone()));
        preview.reload.set_visible(true);
        preview.reload.set_sensitive(false);
        clear(&preview.body);
        preview
            .body
            .append(&gtk::Spinner::builder().spinning(true).vexpand(true).build());
        preview.split.set_show_sidebar(true);
        self.start(
            |app| &app.preview.request,
            async move {
                match source {
                    Source::File(path) => File::load(&client, &id, &path).await,
                    Source::Git => File::changes(&client, &id).await,
                }
            },
            |app, result| {
                let preview = &app.preview;
                clear(&preview.body);
                preview.reload.set_sensitive(true);
                match result {
                    Ok(file) => {
                        preview.name(&file.path);
                        let base = std::path::Path::new(&file.path).parent().map(PathBuf::from);
                        show(&preview.body, Rc::new(file), app.opener(base));
                    }
                    Err(error) => {
                        let note = text(&error.to_string());
                        note.add_css_class("file-document");
                        note.add_css_class("muted");
                        preview.body.append(&note);
                    }
                }
            },
        );
    }
}

fn show(panel: &gtk::Box, file: Rc<File>, open: OpenFile) {
    let bar = gtk::Box::new(gtk::Orientation::Horizontal, 6);
    bar.add_css_class("file-toolbar");
    let stack = gtk::Stack::new();
    stack.set_vexpand(true);
    stack.set_vhomogeneous(false);
    stack.set_hhomogeneous(false);
    if file.kind != Kind::Code {
        if let Some(html) = &file.html {
            let view = webkit6::WebView::builder()
                .network_session(&webkit6::NetworkSession::new_ephemeral())
                .settings(&webkit6::Settings::builder()
                    .enable_javascript(false)
                    .enable_javascript_markup(false)
                    .build())
                .default_content_security_policy("default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'")
                .build();
            view.load_html(html, None);
            stack.add_titled(&view, Some("preview"), "Preview");
        } else {
            let body = gtk::Box::new(gtk::Orientation::Vertical, 10);
            body.add_css_class("file-document");
            reply::append_reply(&body, &file.source(), &[], Some(open));
            stack.add_titled(&transcript_scroller(&body), Some("preview"), "Preview");
        }
        let tabs = gtk::StackSwitcher::builder().stack(&stack).build();
        bar.append(&tabs);
    }
    let source = file.source();
    let count = source.lines().count();
    let unit = if count == 1 { "line" } else { "lines" };
    let summary = text(&format!("{}  ·  {count} {unit}", file.language));
    summary.set_ellipsize(gtk::pango::EllipsizeMode::End);
    summary.set_wrap(false);
    summary.set_hexpand(true);
    summary.add_css_class("muted");
    bar.append(&summary);
    let copy = inbox::icon_button("edit-copy-symbolic", "Copy source");
    copy.connect_clicked(move |button| button.clipboard().set_text(&source));
    bar.append(&copy);
    let code = gtk::Label::builder()
        .selectable(true)
        .xalign(0.)
        .yalign(0.)
        .build();
    code.add_css_class("reply-source");
    let diff = file.language == "Diff";
    theme::reply_markup(&code, move |colors| {
        reply::tokens(
            file.tokens
                .iter()
                .map(|(role, value)| (*role, value.as_str())),
            colors,
        )
    });
    let numbered = gtk::Box::new(gtk::Orientation::Horizontal, 0);
    if !diff {
        let numbers = gtk::Label::builder()
            .label(
                (1..=count)
                    .map(|n| n.to_string())
                    .collect::<Vec<_>>()
                    .join("\n"),
            )
            .justify(gtk::Justification::Right)
            .yalign(0.)
            .build();
        numbers.add_css_class("muted");
        numbers.add_css_class("reply-source");
        numbers.add_css_class("file-numbers");
        numbered.append(&numbers);
    }
    numbered.append(&code);
    let scroll = gtk::ScrolledWindow::builder().child(&numbered).build();
    scroll.add_css_class("file-source");
    stack.add_titled(&scroll, Some("source"), "Source");
    panel.append(&bar);
    panel.append(&stack);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[gtk::test]
    #[ignore = "requires a GTK display"]
    fn git_diff_has_no_extra_line_number_gutter() {
        adw::init().unwrap();
        let preview = Preview::new();
        let file = File {
            path: "Git changes".into(),
            language: "Diff".into(),
            kind: Kind::Code,
            tokens: vec![(
                Some(jet_client::coding::highlight::Ink::Added),
                "+first\n".into(),
            )],
            html: None,
            reader: None,
        };
        show(&preview.body, Rc::new(file), Rc::new(|_| {}));
        let stack = preview
            .body
            .last_child()
            .and_downcast::<gtk::Stack>()
            .unwrap();
        let scroll = stack
            .visible_child()
            .and_downcast::<gtk::ScrolledWindow>()
            .unwrap();
        let line = scroll
            .child()
            .unwrap()
            .first_child()
            .unwrap()
            .first_child()
            .and_downcast::<gtk::Label>()
            .unwrap();
        assert_eq!(line.text(), "+first\n");
    }

    #[gtk::test]
    #[ignore = "requires a display with WebKitGTK"]
    fn html_renders_with_javascript_disabled() {
        adw::init().unwrap();
        let panel = gtk::Box::new(gtk::Orientation::Vertical, 0);
        let file = File {
            path: "guide.html".into(),
            language: "HTML".into(),
            kind: Kind::Html,
            tokens: Vec::new(),
            reader: None,
            html: Some(
                "<title>Static</title><script>document.title='Active'</script><h1>Jet</h1>".into(),
            ),
        };
        show(&panel, Rc::new(file), Rc::new(|_| {}));
        let stack = panel.last_child().and_downcast::<gtk::Stack>().unwrap();
        let view = stack
            .visible_child()
            .and_downcast::<webkit6::WebView>()
            .unwrap();
        let context = gtk::glib::MainContext::default();
        let start = std::time::Instant::now();
        while (view.is_loading() || view.title().is_none()) && start.elapsed().as_secs() < 8 {
            context.iteration(false);
            std::thread::sleep(std::time::Duration::from_millis(5));
        }
        assert_eq!(view.title().as_deref(), Some("Static"));
    }

    #[gtk::test]
    #[ignore = "requires a GTK display"]
    fn documents_open_rendered_and_switch_to_highlighted_source() {
        adw::init().unwrap();
        let preview = Preview::new();
        preview.name("docs/guide.md");
        preview.split.set_show_sidebar(true);
        let file = File {
            path: "docs/guide.md".into(),
            language: "Markdown".into(),
            kind: Kind::Markdown,
            tokens: vec![
                (
                    Some(jet_client::coding::highlight::Ink::Keyword),
                    "# Hello\n\n".into(),
                ),
                (None, "See [example](example.zig)".into()),
            ],
            html: None,
            reader: None,
        };
        show(&preview.body, Rc::new(file), Rc::new(|_| {}));
        let stack = preview
            .body
            .last_child()
            .and_downcast::<gtk::Stack>()
            .unwrap();
        assert_eq!(stack.visible_child_name().as_deref(), Some("preview"));
        stack.set_visible_child_name("source");
        assert_eq!(stack.visible_child_name().as_deref(), Some("source"));
        let scroll = stack
            .visible_child()
            .and_downcast::<gtk::ScrolledWindow>()
            .unwrap();
        let numbers = scroll
            .child()
            .unwrap()
            .first_child()
            .unwrap()
            .first_child()
            .and_downcast::<gtk::Label>()
            .unwrap();
        assert_eq!(numbers.text(), "1\n2\n3");
        assert_eq!(preview.title.text(), "guide.md");
        preview.split.set_show_sidebar(false);
        assert!(preview.reopen.is_visible());
        preview.reopen.emit_clicked();
        assert!(preview.split.shows_sidebar());
        preview.reset();
        assert!(preview.body.first_child().is_none() && !preview.reopen.is_visible());
    }
}
