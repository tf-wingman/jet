mod appearance;
mod coding;
mod creation;
mod inbox;
mod preview;
mod reply;
mod settings;
mod work;

use crate::theme;
use anyhow::{Context, Result};
use clap::Parser;
use jet_client::{
    api::{Meta, ServiceClient, ThreadSelection},
    coding::{
        Instance,
        directory::{Directory as Fleet, REFRESH_INTERVAL, SelectionChange, reconcile},
        transcript::{Entry, Transcript},
    },
    profile,
};
use libadwaita::{self as adw, gtk, prelude::*};
use std::{
    cell::{Cell, RefCell},
    collections::HashMap,
    future::Future,
    path::PathBuf,
    rc::Rc,
};
use tokio::{runtime::Handle, task::AbortHandle};

const APP_ID: &str = "org.jet.Jet";

#[derive(Parser)]
#[command(
    version,
    about = "Open coding threads from saved local and remote connections"
)]
pub struct Arguments {
    #[arg(long)]
    config: Option<PathBuf>,
    /// Choose a saved source for a provider-native thread ID.
    #[arg(long, requires = "thread")]
    target: Option<uuid::Uuid>,
    /// Open a saved reference or, with --target, the provider's thread ID.
    #[arg(long)]
    thread: Option<String>,
}

struct Connection {
    path: PathBuf,
    thread: Option<ThreadSelection>,
}

impl Connection {
    fn load(args: Arguments) -> Result<Self> {
        let path = match args.config {
            Some(path) => path,
            None => profile::default_path()?,
        };
        let thread = ThreadSelection::from_arguments(args.target, args.thread)?;
        Ok(Self { path, thread })
    }
}

#[derive(Default)]
struct Request {
    pending: RefCell<Option<AbortHandle>>,
    generation: Cell<u64>,
}

impl Request {
    fn cancel(&self) -> u64 {
        if let Some(request) = self.pending.take() {
            request.abort();
        }
        let generation = self.generation.get() + 1;
        self.generation.set(generation);
        generation
    }
}

#[derive(Clone, Copy)]
struct ReadingPosition {
    page_start: Option<u64>,
    offset: f64,
}

struct Desktop {
    runtime: Handle,
    connection: Connection,
    client: RefCell<Option<ServiceClient>>,
    connect_request: Request,
    add_host_request: Request,
    fleet_request: Request,
    transcript_request: Request,
    refresh_after_load: Cell<bool>,
    preview: preview::Preview,
    working: appearance::Line,
    work_rows: RefCell<HashMap<String, Rc<work::WorkRow>>>,
    transcript_rows: RefCell<HashMap<Vec<u64>, gtk::Widget>>,
    fleet: RefCell<Fleet>,
    selected: RefCell<Option<Instance>>,
    meta: RefCell<Option<Meta>>,
    transcript: RefCell<Option<Transcript>>,
    reading_positions: RefCell<HashMap<(String, String), ReadingPosition>>,
    pending_offset: Cell<Option<f64>>,
    window: adw::ApplicationWindow,
    split: adw::OverlaySplitView,
    inbox: inbox::Inbox,
    empty: gtk::Box,
    restore_request: Request,
    startup: Cell<bool>,
    connect_button: gtk::Button,
    connection_label: gtk::Label,
    new_instance: gtk::Button,
    coding: coding::Composer,
    fleet_status: gtk::Label,
    refresh: gtk::Button,
    instance_title: gtk::Label,
    instance_details: gtk::Label,
    transcript_status: gtk::Label,
    entries: gtk::Box,
    transcript_scroll: gtk::ScrolledWindow,
    previous_entries: gtk::Button,
    next_entries: gtk::Button,
    latest_entries: gtk::Button,
}

pub fn run(args: Arguments) -> Result<u8> {
    let connection = Rc::new(RefCell::new(Some(Connection::load(args)?)));
    let runtime = tokio::runtime::Runtime::new().context("Start the network runtime")?;
    let handle = runtime.handle().clone();
    let app = adw::Application::builder().application_id(APP_ID).build();
    let desktop = RefCell::new(None::<Rc<Desktop>>);
    app.connect_activate(move |app| {
        if let Some(active) = desktop.borrow().as_ref() {
            active.window.present();
            return;
        }
        let Some(settings) = connection.take() else {
            return;
        };
        let active = Desktop::new(app, handle.clone(), settings);
        active.window.present();
        active.connect();
        *desktop.borrow_mut() = Some(active);
    });
    Ok(app.run_with_args::<&str>(&[]).get())
}

impl Desktop {
    fn new(app: &adw::Application, runtime: Handle, connection: Connection) -> Rc<Self> {
        let window = adw::ApplicationWindow::builder()
            .application(app)
            .title("Jet")
            .default_width(1140)
            .default_height(760)
            .build();
        window.add_css_class("coding");

        let split = adw::OverlaySplitView::builder()
            .min_sidebar_width(272.0)
            .max_sidebar_width(272.0)
            .sidebar_width_unit(adw::LengthUnit::Px)
            .show_sidebar(true)
            .build();
        let preview = preview::Preview::new();
        let narrow = adw::Breakpoint::new(
            adw::BreakpointCondition::parse("max-width: 1000px").expect("valid breakpoint"),
        );
        narrow.add_setter(&preview.split, "collapsed", Some(&true.to_value()));
        window.add_breakpoint(narrow);
        let breakpoint = adw::Breakpoint::new(
            adw::BreakpointCondition::parse("max-width: 660px").expect("valid breakpoint"),
        );
        breakpoint.add_setter(&split, "collapsed", Some(&true.to_value()));
        breakpoint.add_setter(&split, "show-sidebar", Some(&false.to_value()));
        breakpoint.add_setter(&preview.split, "collapsed", Some(&true.to_value()));
        window.add_breakpoint(breakpoint);
        window.set_content(Some(&split));

        let form = column(6);
        let connection_label = text("Jet service");
        form.append(&connection_label);
        let connect_button = gtk::Button::with_label("Reconnect");
        form.append(&connect_button);
        let add_host = inbox::navigation("list-add-symbolic", "Add host");
        let new_instance = inbox::navigation("document-new-symbolic", "New thread");
        new_instance.set_sensitive(false);
        let fleet_status = text("");
        fleet_status.add_css_class("muted");
        let refresh = inbox::navigation("view-refresh-symbolic", "Refresh threads");
        let preferences = inbox::navigation("preferences-system-symbolic", "Preferences");
        let inbox = inbox::Inbox::new(
            &split,
            &form,
            &new_instance,
            &fleet_status,
            &add_host,
            &refresh,
            &preferences,
        );
        let instance_title = text("Jet");
        instance_title.add_css_class("session-title");
        instance_title.set_ellipsize(gtk::pango::EllipsizeMode::Middle);
        instance_title.set_wrap(false);
        let instance_details = text("");
        instance_details.set_selectable(true);
        instance_details.add_css_class("session-details");
        let options = gtk::Box::new(gtk::Orientation::Vertical, 1);
        let reveal_detail = inbox::navigation("document-properties-symbolic", "Thread details");
        instance_details.set_visible(false);
        let copy_id = inbox::navigation("edit-copy-symbolic", "Copy thread ID");
        options.append(&reveal_detail);
        options.append(&instance_details);
        options.append(&copy_id);
        let details = inbox::popover(&options);
        let describe = instance_details.downgrade();
        reveal_detail.connect_clicked(move |_| {
            if let Some(describe) = describe.upgrade() {
                describe.set_visible(!describe.is_visible());
            }
        });
        let context = gtk::MenuButton::builder()
            .icon_name("view-more-symbolic")
            .popover(&details)
            .build();
        context.add_css_class("flat");
        context.update_property(&[gtk::accessible::Property::Label("Thread actions")]);
        let threads = inbox::icon_button("sidebar-show-symbolic", "Show Inbox");
        let header = gtk::Box::new(gtk::Orientation::Horizontal, 4);
        header.add_css_class("session-header");
        header.append(&threads);
        header.append(&instance_title);
        header.append(&context);
        let spacer = gtk::Box::new(gtk::Orientation::Horizontal, 0);
        spacer.set_hexpand(true);
        header.append(&spacer);
        header.append(&preview.reopen);
        header.append(&gtk::WindowControls::new(gtk::PackType::End));
        let handle = gtk::WindowHandle::new();
        handle.set_child(Some(&header));
        let layout = split.clone();
        threads.connect_clicked(move |_| layout.set_show_sidebar(!layout.shows_sidebar()));
        let toggle = threads.downgrade();
        split.connect_show_sidebar_notify(move |layout| {
            if let Some(toggle) = toggle.upgrade() {
                toggle.set_visible(!layout.shows_sidebar() || layout.is_collapsed());
            }
        });
        threads.set_visible(false);

        let content = gtk::Box::new(gtk::Orientation::Vertical, 0);
        content.set_margin_top(8);
        content.set_margin_end(8);
        content.set_margin_bottom(8);
        content.set_margin_start(8);
        content.add_css_class("conversation");
        content.append(&handle);
        preview.split.set_content(Some(&content));
        split.set_content(Some(&preview.split));
        let empty = column(14);
        empty.set_visible(false);
        empty.set_hexpand(true);
        empty.set_valign(gtk::Align::Center);
        let transcript_status = text("");
        content.append(&transcript_status);
        let entries = gtk::Box::new(gtk::Orientation::Vertical, 0);
        let previous_entries = gtk::Button::with_label("Earlier entries");
        let next_entries = gtk::Button::with_label("Later entries");
        let latest_entries = gtk::Button::with_label("Jump to latest");
        for button in [&previous_entries, &next_entries, &latest_entries] {
            button.add_css_class("flat");
        }
        let paging = buttons(&[&previous_entries, &next_entries, &latest_entries]);
        paging.set_halign(gtk::Align::Center);
        content.append(&paging);

        let coding = coding::Composer::new();
        let timeline = gtk::Box::new(gtk::Orientation::Vertical, 10);
        timeline.add_css_class("timeline");
        let working = appearance::Line::new();
        for panel in [&timeline, &coding.container, &working.widget] {
            panel.set_margin_start(48);
            panel.set_margin_end(48);
            let weak = panel.downgrade();
            preview.split.connect_show_sidebar_notify(move |layout| {
                if let Some(panel) = weak.upgrade() {
                    let margin = if layout.shows_sidebar() { 16 } else { 48 };
                    panel.set_margin_start(margin);
                    panel.set_margin_end(margin);
                }
            });
        }
        timeline.append(&empty);
        timeline.append(&entries);
        timeline.append(coding.activity());
        timeline.set_hexpand(true);
        let transcript_scroll = transcript_scroller(&timeline);
        let adjust = transcript_scroll.vadjustment();
        let previous_max = Cell::new(0.0_f64);
        adjust.connect_changed(move |adjust| {
            let last = previous_max.replace(adjust.upper() - adjust.page_size());
            if adjust.value() >= last - 32.0 {
                adjust.set_value(adjust.upper() - adjust.page_size());
            }
        });
        content.append(&transcript_scroll);
        content.append(&working.widget);
        coding.container.set_margin_bottom(11);
        coding.container.set_hexpand(true);
        content.append(&coding.container);

        let desktop = Rc::new(Self {
            runtime,
            connection,
            client: RefCell::default(),
            connect_request: Request::default(),
            add_host_request: Request::default(),
            fleet_request: Request::default(),
            transcript_request: Request::default(),
            refresh_after_load: Cell::default(),
            preview,
            working,
            work_rows: RefCell::default(),
            transcript_rows: RefCell::default(),
            fleet: RefCell::default(),
            selected: RefCell::default(),
            meta: RefCell::default(),
            transcript: RefCell::default(),
            reading_positions: RefCell::default(),
            pending_offset: Cell::default(),
            window,
            split,
            inbox,
            empty,
            restore_request: Request::default(),
            startup: Cell::new(false),
            connect_button,
            connection_label,
            new_instance,
            coding,
            fleet_status,
            refresh,
            instance_title,
            instance_details,
            transcript_status,
            entries,
            transcript_scroll,
            previous_entries,
            next_entries,
            latest_entries,
        });
        desktop.on_click(&add_host, Self::add_host);
        desktop.wire();
        desktop.wire_preview();
        desktop.wire_coding();
        desktop.fleet_buttons(false);
        desktop.transcript_buttons(false);
        desktop.preferences(&preferences);
        desktop.on_click(&copy_id, {
            let details = details.downgrade();
            move |app| {
                if let Some(instance) = app.selected.borrow().as_ref() {
                    app.window.clipboard().set_text(&instance.id);
                }
                if let Some(details) = details.upgrade() {
                    details.popdown();
                }
            }
        });
        let app = Rc::downgrade(&desktop);
        details.connect_closed(move |_| {
            if let Some(app) = app.upgrade() {
                app.instance_details.set_visible(false);
                app.queue_editor_focus();
            }
        });
        desktop
    }

    fn wire(self: &Rc<Self>) {
        self.wire_inbox();
        let app = Rc::downgrade(self);
        gtk::glib::timeout_add_local(REFRESH_INTERVAL, move || {
            let Some(app) = app.upgrade() else {
                return gtk::glib::ControlFlow::Break;
            };
            app.poll_fleet();
            gtk::glib::ControlFlow::Continue
        });
        self.on_click(&self.connect_button, Self::connect);
        self.on_click(&self.new_instance, Self::create_instance);
        self.on_click(&self.refresh, Self::refresh_fleet);
        self.on_click(&self.previous_entries, |app| app.page_transcript(false));
        self.on_click(&self.next_entries, |app| app.page_transcript(true));
        self.on_click(&self.latest_entries, |app| {
            let adjust = app.transcript_scroll.vadjustment();
            adjust.set_value(adjust.upper() - adjust.page_size());
            if app
                .transcript
                .borrow()
                .as_ref()
                .is_some_and(|page| page.next_cursor.is_some())
            {
                app.load_transcript(None);
            }
        });
        let latest = self.latest_entries.downgrade();
        let later = self.next_entries.downgrade();
        self.transcript_scroll
            .vadjustment()
            .connect_value_changed(move |adjust| {
                if let Some(latest) = latest.upgrade() {
                    latest.set_visible(
                        later.upgrade().is_some_and(|button| button.is_visible())
                            || adjust.value() < adjust.upper() - adjust.page_size() - 32.0,
                    );
                }
            });
    }

    fn on_click(self: &Rc<Self>, button: &gtk::Button, action: impl Fn(&Rc<Self>) + 'static) {
        let app = Rc::downgrade(self);
        button.connect_clicked(move |_| {
            if let Some(app) = app.upgrade() {
                action(&app)
            }
        });
    }

    fn setup_theme(&self, themes: &gtk::DropDown, controls: &gtk::Box, font: &gtk::SpinButton) {
        let path = self.connection.path.with_file_name("coding-desktop-theme");
        let index = theme::load(Some(&path)).unwrap_or_else(|error| {
            set_status(
                &self.connection_label,
                &format!("Theme preference: {error}"),
                true,
            );
            0
        });
        let provider = gtk::CssProvider::new();
        gtk::style_context_add_provider_for_display(
            &gtk::prelude::WidgetExt::display(&self.window),
            &provider,
            gtk::STYLE_PROVIDER_PRIORITY_APPLICATION,
        );
        themes.set_selected(index);
        let zoom_path = self.connection.path.with_file_name("coding-desktop-zoom");
        let zoom = Rc::new(Cell::new(
            std::fs::read_to_string(&zoom_path)
                .ok()
                .and_then(|s| s.trim().parse::<u32>().ok())
                .unwrap_or(100)
                .clamp(50, 200),
        ));
        let size = Rc::new(Cell::new(font.value_as_int()));
        theme::apply(&provider, index, zoom.get(), size.get());
        font.connect_value_changed({
            let size = size.clone();
            let themes = themes.clone();
            let zoom = zoom.clone();
            let provider = provider.clone();
            move |font| {
                size.set(font.value_as_int());
                theme::apply(&provider, themes.selected(), zoom.get(), size.get());
            }
        });
        let reset = gtk::Button::with_label(&format!("{}%", zoom.get()));
        let group = gtk::gio::SimpleActionGroup::new();
        for (name, label, delta) in [("out", "−", -10i32), ("reset", "100%", 0), ("in", "+", 10)]
        {
            let action = gtk::gio::SimpleAction::new(name, None);
            let provider = provider.clone();
            let zoom = zoom.clone();
            let themes = themes.clone();
            let path = zoom_path.clone();
            let status = self.connection_label.downgrade();
            let size = size.clone();
            let indicator = reset.downgrade();
            action.connect_activate(move |_, _| {
                let next = if delta == 0 {
                    100
                } else {
                    (zoom.get() as i32 + delta).clamp(50, 200) as u32
                };
                zoom.set(next);
                if let Some(button) = indicator.upgrade() {
                    button.set_label(&format!("{next}%"));
                }
                theme::apply(&provider, themes.selected(), next, size.get());
                let saved = (|| -> std::io::Result<()> {
                    if let Some(parent) = path.parent() {
                        std::fs::create_dir_all(parent)?;
                    }
                    std::fs::write(&path, next.to_string())
                })();
                if let (Err(error), Some(status)) = (saved, status.upgrade()) {
                    set_status(&status, &format!("Saving zoom: {error}"), true);
                }
            });
            group.add_action(&action);
            let button = if name == "reset" {
                reset.clone()
            } else {
                gtk::Button::with_label(label)
            };
            button.set_tooltip_text(Some(match name {
                "out" => "Zoom out",
                "in" => "Zoom in",
                _ => "Reset zoom",
            }));
            button.set_action_name(Some(&format!("zoom.{name}")));
            controls.append(&button);
        }
        self.window.insert_action_group("zoom", Some(&group));
        controls.insert_action_group("zoom", Some(&group));
        let shortcuts = gtk::ShortcutController::new();
        shortcuts.set_scope(gtk::ShortcutScope::Global);
        for (trigger, action) in [
            ("<Control>plus", "in"),
            ("<Control>equal", "in"),
            ("<Control>minus", "out"),
            ("<Control>0", "reset"),
        ] {
            shortcuts.add_shortcut(gtk::Shortcut::new(
                gtk::ShortcutTrigger::parse_string(trigger),
                Some(gtk::NamedAction::new(&format!("zoom.{action}"))),
            ));
        }
        self.window.add_controller(shortcuts);
        let status = self.connection_label.downgrade();
        themes.connect_selected_notify({
            let provider = provider.clone();
            let zoom = zoom.clone();
            let size = size.clone();
            move |themes| {
                theme::apply(&provider, themes.selected(), zoom.get(), size.get());
                if let (Err(error), Some(status)) = (
                    theme::save(Some(&path), themes.selected()),
                    status.upgrade(),
                ) {
                    set_status(&status, &format!("Saving theme preference: {error}"), true);
                }
            }
        });
        let dropdown = themes.downgrade();
        let handler = adw::StyleManager::default().connect_dark_notify(move |_| {
            if dropdown
                .upgrade()
                .is_some_and(|themes| themes.selected() == 0)
            {
                theme::apply(&provider, 0, zoom.get(), size.get());
            }
        });
        let handler = RefCell::new(Some(handler));
        self.window.connect_close_request(move |_| {
            if let Some(handler) = handler.take() {
                adw::StyleManager::default().disconnect(handler)
            }
            gtk::glib::Propagation::Proceed
        });
    }

    fn add_host(self: &Rc<Self>) {
        let Some(tools) = self
            .meta
            .borrow()
            .as_ref()
            .map(|meta| meta.connectors.clone())
            .filter(|tools| !tools.is_empty())
        else {
            set_status(
                &self.connection_label,
                "Connect to Jet to load available tools.",
                true,
            );
            return;
        };
        self.inbox.close_settings();
        let dialog = gtk::Window::builder()
            .title("Add host")
            .transient_for(&self.window)
            .modal(true)
            .default_width(440)
            .build();
        dialog.add_css_class("coding");
        let fields = column(10);
        fields.add_css_class("host-form");
        let transport = creation::dropdown(
            &fields,
            "Connection",
            ["SSH".into(), "Local".into()].into_iter(),
        );
        let alias = gtk::Entry::builder()
            .placeholder_text("user@host or SSH alias")
            .build();
        let host_label = field_label("SSH host or alias", &alias);
        fields.append(&host_label);
        fields.append(&alias);
        let hint = text("Use the coding tool on the machine running Jet.");
        hint.add_css_class("muted");
        hint.set_visible(false);
        fields.append(&hint);
        let address = alias.clone();
        transport.connect_selected_notify(move |picker| {
            let local = picker.selected() == 1;
            address.set_visible(!local);
            host_label.set_visible(!local);
            hint.set_visible(local);
        });
        let name = gtk::Entry::new();
        let provider = creation::dropdown(
            &fields,
            "Coding tool",
            tools.iter().map(|tool| tool.name.clone()),
        );
        let port = gtk::Entry::new();
        let secret = gtk::Entry::new();
        name.set_placeholder_text(Some("Optional display name"));
        fields.append(&field_label("Connection name", &name));
        fields.append(&name);
        let port_label = field_label("Server port", &port);
        let secret_label = field_label("Local password file", &secret);
        fields.append(&port_label);
        fields.append(&port);
        fields.append(&secret_label);
        fields.append(&secret);
        let update = {
            let port = port.clone();
            let secret = secret.clone();
            let tools = tools.clone();
            move |picker: &gtk::DropDown| {
                let Some(tool) = tools.get(picker.selected() as usize) else {
                    return;
                };
                port.set_visible(tool.default_port.is_some());
                port_label.set_visible(tool.default_port.is_some());
                port.set_text(&tool.default_port.map(|p| p.to_string()).unwrap_or_default());
                secret.set_visible(tool.password_required);
                secret_label.set_visible(tool.password_required);
                secret.set_text("");
            }
        };
        update(&provider);
        provider.connect_selected_notify(update);
        let status = text("");
        let close = gtk::Button::with_label("Close");
        let save = gtk::Button::with_label("Verify and save");
        save.add_css_class("suggested-action");
        fields.append(&status);
        fields.append(&buttons(&[&close, &save]));
        dialog.set_child(Some(&fields));
        dialog.set_default_widget(Some(&save));
        let weak_dialog = dialog.downgrade();
        close.connect_clicked(move |_| {
            if let Some(dialog) = weak_dialog.upgrade() {
                dialog.close();
            }
        });
        let weak_dialog = dialog.downgrade();
        self.on_click(&save, {
            let save = save.downgrade();
            move |app| {
                let Some(save) = save.upgrade() else { return };
                let Some(choice) = tools.get(provider.selected() as usize) else {
                    return;
                };
                let connection = if transport.selected() == 1 {
                    jet_client::ssh::SshConnection::local(
                        &name.text(),
                        choice,
                        &port.text(),
                        &secret.text(),
                    )
                } else {
                    jet_client::ssh::SshConnection::from_fields(
                        &name.text(),
                        &alias.text(),
                        choice,
                        &port.text(),
                        &secret.text(),
                    )
                };
                let connection = match connection {
                    Ok(connection) => connection,
                    Err(error) => {
                        set_status(&status, &error.to_string(), true);
                        return;
                    }
                };
                save.set_sensitive(false);
                set_status(&status, "Verifying connection…", false);
                let dialog = weak_dialog.clone();
                let status = status.clone();
                app.start(
                    |app| &app.add_host_request,
                    async move { connection.save().await },
                    move |app, result| {
                        save.set_sensitive(true);
                        match result {
                            Ok(host) => {
                                set_status(
                                    &status,
                                    &format!(
                                        "{} · {}@{} · {}",
                                        host.label, host.account, host.hostname, host.version
                                    ),
                                    false,
                                );
                                if let Some(dialog) = dialog.upgrade() {
                                    dialog.close();
                                }
                                app.show_hosts();
                            }
                            Err(error) => set_status(&status, &error.to_string(), true),
                        }
                    },
                );
            }
        });
        dialog.present();
    }

    fn connect(self: &Rc<Self>) {
        self.fleet_request.cancel();
        self.restore_request.cancel();
        self.save_draft();
        self.save_reading_position();
        self.startup.set(true);
        self.new_instance.set_sensitive(false);
        self.client.take();
        self.meta.take();
        self.reset_selection();
        self.clear_fleet();
        self.connect_button.set_sensitive(false);
        set_status(&self.connection_label, "Connecting…", false);
        self.start(
            |app| &app.connect_request,
            async move {
                let client = ServiceClient::local()?;
                let meta = client.connect().await?;
                Ok((client, meta))
            },
            |app, result| {
                app.connect_button.set_sensitive(true);
                match result {
                    Ok((client, meta)) => {
                        let label = meta
                            .deployment
                            .label
                            .as_deref()
                            .unwrap_or(client.base.as_str());
                        set_status(&app.connection_label, label, false);
                        app.inbox.close_settings();
                        app.new_instance.set_sensitive(
                            meta.capabilities
                                .iter()
                                .any(|capability| capability == "coding_turns"),
                        );
                        app.meta.replace(Some(meta));
                        app.client.replace(Some(client));
                        app.refresh_fleet();
                    }
                    Err(error) => {
                        set_status(
                            &app.connection_label,
                            &format!("Connection failed · {error:#}"),
                            true,
                        );
                        app.open_connection_settings();
                    }
                }
            },
        );
    }

    fn clear_fleet(&self) {
        self.fleet.replace(Fleet::default());
        self.inbox.reset();
        clear(&self.inbox.open_rows);
        clear(&self.inbox.draft_rows);
        self.fleet_status.set_text("");
        self.fleet_buttons(false);
    }

    fn reset_selection(self: &Rc<Self>) {
        self.transcript_request.cancel();
        self.preview.reset();
        self.selected.take();
        self.pending_offset.set(None);
        self.open_composer();
        self.transcript.take();
        self.instance_title.set_text("Jet");
        self.empty.set_visible(false);
        self.instance_details.set_text("");
        self.transcript_status.set_text("");
        clear(&self.entries);
        self.work_rows.borrow_mut().clear();
        self.transcript_rows.borrow_mut().clear();
        self.transcript_buttons(false);
    }

    fn refresh_fleet(self: &Rc<Self>) {
        self.load_fleet(false);
    }

    fn poll_fleet(self: &Rc<Self>) {
        if self.fleet_request.pending.borrow().is_none() {
            self.load_fleet(true);
        }
    }

    fn load_fleet(self: &Rc<Self>, background: bool) {
        let Some(client) = self.client.borrow().clone() else {
            return;
        };
        let ended = self.inbox.ended.get();
        if !background {
            self.fleet_buttons(true);
            set_status(&self.fleet_status, "Loading threads…", false);
        }
        self.start(
            |app| &app.fleet_request,
            async move { Fleet::load(&client, ended).await },
            move |app, result| {
                match result {
                    Ok(page) => app.apply_fleet(page, background),
                    Err(_) if background && !app.startup.get() => {}
                    Err(error) => set_status(
                        &app.fleet_status,
                        &format!("Loading threads failed · {error:#}"),
                        true,
                    ),
                }
                app.fleet_buttons(false);
            },
        );
    }

    fn apply_fleet(self: &Rc<Self>, page: Fleet, background: bool) {
        let selected = self.selected.borrow().clone();
        let changed = *self.fleet.borrow() != page;
        let previous = self.fleet.replace(page);
        // A newly created or explicitly opened thread may not be indexed yet.
        if let Some(selected) = selected
            && (self.coding_unavailable() || previous.items.iter().any(|i| i.id == selected.id))
        {
            match self.listed_selection(&selected) {
                Some(next) if next.id != selected.id => {
                    self.open_instance(next);
                    return;
                }
                None => {
                    self.save_draft();
                    self.reset_selection();
                    self.render_inbox();
                    return;
                }
                _ => {}
            }
        }
        if changed || !background || self.startup.get() {
            self.render_inbox();
        }
        self.restore_selection();
    }

    fn fleet_buttons(&self, loading: bool) {
        self.refresh
            .set_sensitive(!loading && self.client.borrow().is_some());
    }

    fn open_instance(self: &Rc<Self>, instance: Instance) {
        self.save_draft();
        self.save_reading_position();
        self.transcript_request.cancel();
        self.preview.reset();
        self.transcript.take();
        clear(&self.entries);
        self.work_rows.borrow_mut().clear();
        self.transcript_rows.borrow_mut().clear();
        self.describe_instance(&instance);
        self.save_thread(&instance);
        self.selected.replace(Some(instance));
        if self.split.is_collapsed() {
            self.split.set_show_sidebar(false);
        }
        self.empty.set_visible(false);
        self.open_composer();
        self.render_inbox();
        let position = self
            .reading_key()
            .and_then(|key| self.reading_positions.borrow().get(&key).copied());
        self.pending_offset.set(position.map(|value| value.offset));
        self.load_transcript_page(None, position.and_then(|value| value.page_start));
        self.focus_editor();
    }

    fn apply_instance_settings(&self, instance: Instance, deployment: &str) {
        if self
            .meta
            .borrow()
            .as_ref()
            .is_some_and(|meta| meta.deployment.id == deployment)
            && self
                .selected
                .borrow()
                .as_ref()
                .is_some_and(|selected| selected.id == instance.id)
        {
            self.describe_instance(&instance);
            self.selected.replace(Some(instance));
            self.render_composer();
        }
    }

    fn describe_instance(&self, instance: &Instance) {
        let host = instance
            .target
            .label
            .as_deref()
            .unwrap_or(&instance.target.id);
        let workspace = PathBuf::from(&instance.workspace);
        let name = workspace
            .file_name()
            .and_then(|name| name.to_str())
            .unwrap_or("/");
        self.instance_title
            .set_text(&format!("{name}  /  {}", instance.label));
        self.instance_title
            .set_tooltip_text(Some(&instance.workspace));
        self.instance_details.set_text(&format!(
            "{host} · {} / {} · {} · {}\n{}",
            instance.tool_name,
            instance.model,
            instance.status,
            instance.reachability,
            format_args!("{}\n{}", instance.workspace, instance.id)
        ));
    }

    fn reading_key(&self) -> Option<(String, String)> {
        Some((
            self.meta.borrow().as_ref()?.deployment.id.clone(),
            self.selected.borrow().as_ref()?.id.clone(),
        ))
    }

    fn save_reading_position(&self) {
        let transcript = self.transcript.borrow();
        let (Some(key), Some(transcript)) = (self.reading_key(), transcript.as_ref()) else {
            return;
        };
        let adjust = self.transcript_scroll.vadjustment();
        let page_start = transcript
            .next_cursor
            .as_ref()
            .and_then(|_| transcript.items.first().map(|entry| entry.sequence));
        self.reading_positions.borrow_mut().insert(
            key,
            ReadingPosition {
                page_start,
                offset: adjust.value(),
            },
        );
    }

    fn restore_reading_offset(self: &Rc<Self>) {
        let (Some(offset), Some(key)) = (self.pending_offset.take(), self.reading_key()) else {
            return;
        };
        let app = Rc::downgrade(self);
        let layout_pending = Cell::new(true);
        self.transcript_scroll.add_tick_callback(move |scroll, _| {
            // Wait for the populated transcript to receive its allocation.
            if layout_pending.replace(false) {
                return gtk::glib::ControlFlow::Continue;
            }
            if app
                .upgrade()
                .is_some_and(|app| app.reading_key().as_ref() == Some(&key))
            {
                scroll.vadjustment().set_value(offset);
            }
            gtk::glib::ControlFlow::Break
        });
    }

    fn page_transcript(self: &Rc<Self>, forward: bool) {
        let next = self.transcript.borrow().as_ref().and_then(|page| {
            if forward {
                page.next_cursor.clone()
            } else {
                page.previous_cursor.clone()
            }
        });
        if let Some(cursor) = next {
            self.load_transcript(Some(cursor))
        }
    }

    fn thread_id(&self) -> Option<String> {
        Some(self.selected.borrow().as_ref()?.id.clone())
    }

    fn load_transcript(self: &Rc<Self>, cursor: Option<String>) {
        self.load_transcript_page(cursor, None);
    }

    fn refresh_transcript(self: &Rc<Self>) {
        if self
            .transcript
            .borrow()
            .as_ref()
            .is_some_and(|page| page.next_cursor.is_some())
        {
            return;
        }
        // A busy remote turn may advance faster than a round trip over SSH.
        // Let the current page land, then fetch the newest revision just once.
        if self.transcript_request.pending.borrow().is_some() {
            self.refresh_after_load.set(true);
        } else {
            self.load_transcript(None);
        }
    }

    fn load_transcript_page(self: &Rc<Self>, cursor: Option<String>, page_start: Option<u64>) {
        self.refresh_after_load.set(false);
        let (Some(client), Some(id)) = (self.client.borrow().clone(), self.thread_id()) else {
            set_status(
                &self.transcript_status,
                "Open a thread to view its history.",
                false,
            );
            self.transcript_buttons(false);
            return;
        };
        let mut path = page_path(
            &format!("conversations/{id}/entries"),
            None,
            cursor.as_deref(),
        );
        if let Some(sequence) = page_start {
            path.push_str(&format!("&after={}", sequence.saturating_sub(1)));
        }
        self.transcript_buttons(true);
        if cursor.is_some() || self.transcript.borrow().is_none() {
            set_status(&self.transcript_status, "Loading Conversation…", false);
        }
        self.start(
            |app| &app.transcript_request,
            async move { client.get::<Transcript>(&path).await },
            |app, result| {
                match result {
                    Ok(page) => {
                        let mut existing = app.transcript_rows.take();
                        let previous = app.transcript.take();
                        let prior: HashMap<_, _> = previous
                            .iter()
                            .flat_map(|page| &page.items)
                            .map(|entry| (entry.sequence, entry))
                            .collect();
                        let mut rendered = HashMap::new();
                        let mut saved = std::collections::HashSet::new();
                        let mut tail: Option<gtk::Widget> = None;
                        for row in page.rows() {
                            if let Some(work) = &row[0].work {
                                saved.insert(work.request_id.as_str());
                                if let Some(widget) = app.show_work_evidence(work, &app.entries) {
                                    app.entries.reorder_child_after(&widget, tail.as_ref());
                                    tail = Some(widget.upcast());
                                }
                            }
                            let key: Vec<_> = row.iter().map(|entry| entry.sequence).collect();
                            let reusable = row.iter().all(|entry| {
                                prior
                                    .get(&entry.sequence)
                                    .is_some_and(|old| same_content(old, entry))
                            });
                            let widget = if reusable {
                                existing.remove(&key)
                            } else {
                                None
                            };
                            let widget = widget.unwrap_or_else(|| {
                                let widget: gtk::Widget = if row[0].activity() {
                                    let details = gtk::Box::new(gtk::Orientation::Vertical, 4);
                                    for entry in row {
                                        details.append(&entry_widget(app, entry));
                                    }
                                    let expander = gtk::Expander::builder()
                                        .label(format!("Conversation details · {}", row.len()))
                                        .child(&details)
                                        .build();
                                    expander.add_css_class("muted");
                                    expander.upcast()
                                } else {
                                    entry_widget(app, &row[0]).upcast()
                                };
                                app.entries.append(&widget);
                                widget
                            });
                            app.entries.reorder_child_after(&widget, tail.as_ref());
                            tail = Some(widget.clone());
                            rendered.insert(key, widget);
                        }
                        for widget in existing.into_values() {
                            app.entries.remove(&widget);
                        }
                        app.transcript_rows.replace(rendered);
                        let status = if page.items.is_empty() {
                            "No entries in this Conversation."
                        } else {
                            ""
                        };
                        set_status(&app.transcript_status, status, false);
                        app.work_rows.borrow_mut().retain(|id, row| {
                            if saved.contains(id.as_str()) {
                                return true;
                            }
                            if row.widget.parent().as_ref() == Some(app.entries.upcast_ref()) {
                                app.entries.remove(&row.widget);
                                return false;
                            }
                            row.widget.parent().is_some()
                        });
                        app.transcript.replace(Some(page));
                        app.restore_reading_offset();
                    }
                    Err(error) => set_status(
                        &app.transcript_status,
                        &format!("Loading Conversation failed · {error:#}"),
                        true,
                    ),
                }
                app.transcript_buttons(false);
                if app.refresh_after_load.replace(false) {
                    app.refresh_transcript();
                }
            },
        );
    }

    fn transcript_buttons(&self, loading: bool) {
        let transcript = self.transcript.borrow();
        let earlier = transcript
            .as_ref()
            .is_some_and(|page| page.previous_cursor.is_some());
        let later = transcript
            .as_ref()
            .is_some_and(|page| page.next_cursor.is_some());
        self.previous_entries.set_visible(earlier);
        self.previous_entries.set_sensitive(!loading && earlier);
        self.next_entries.set_visible(later);
        self.next_entries.set_sensitive(!loading && later);
        let adjust = self.transcript_scroll.vadjustment();
        self.latest_entries
            .set_visible(later || adjust.value() < adjust.upper() - adjust.page_size() - 32.0);
        self.latest_entries
            .set_sensitive(!loading && self.thread_id().is_some());
    }

    fn start<T: Send + 'static>(
        self: &Rc<Self>,
        request: fn(&Self) -> &Request,
        operation: impl Future<Output = Result<T>> + Send + 'static,
        complete: impl FnOnce(&Rc<Self>, Result<T>) + 'static,
    ) {
        let generation = request(self).cancel();
        let worker = self.runtime.spawn(operation);
        request(self).pending.replace(Some(worker.abort_handle()));
        // A generation is local to this request lane. Cancelled reads never deliver their body.
        let app = Rc::downgrade(self);
        gtk::glib::spawn_future_local(async move {
            let outcome = worker.await;
            let Some(app) = app.upgrade() else { return };
            let request = request(&app);
            if generation == request.generation.get() {
                request.pending.take();
                complete(
                    &app,
                    outcome.map_err(anyhow::Error::from).and_then(|value| value),
                );
            }
        });
    }
}

fn page_path(path: &str, lifecycle: Option<&str>, cursor: Option<&str>) -> String {
    let mut query = url::form_urlencoded::Serializer::new(String::new());
    query.append_pair("limit", "50");
    if let Some(value) = lifecycle {
        query.append_pair("lifecycle", value);
    }
    if let Some(value) = cursor {
        query.append_pair("cursor", value);
    }
    format!("{path}?{}", query.finish())
}

fn column(spacing: i32) -> gtk::Box {
    let panel = gtk::Box::new(gtk::Orientation::Vertical, spacing);
    panel.set_margin_top(12);
    panel.set_margin_bottom(12);
    panel.set_margin_start(12);
    panel.set_margin_end(12);
    panel
}

fn clear(panel: &gtk::Box) {
    while let Some(child) = panel.first_child() {
        panel.remove(&child)
    }
}

fn text(value: &str) -> gtk::Label {
    gtk::Label::builder()
        .label(value)
        .xalign(0.0)
        .wrap(true)
        .wrap_mode(gtk::pango::WrapMode::WordChar)
        .max_width_chars(80)
        .build()
}

fn field_label(title: &str, entry: &gtk::Entry) -> gtk::Label {
    let label = text(title);
    entry.update_property(&[gtk::accessible::Property::Label(title)]);
    label
}

fn buttons(items: &[&gtk::Button]) -> gtk::Box {
    let bar = gtk::Box::new(gtk::Orientation::Horizontal, 6);
    for item in items {
        bar.append(*item)
    }
    bar
}

fn scroller(child: &impl IsA<gtk::Widget>) -> gtk::ScrolledWindow {
    gtk::ScrolledWindow::builder()
        .hscrollbar_policy(gtk::PolicyType::Never)
        .vexpand(true)
        .child(child)
        .build()
}

fn transcript_scroller(timeline: &gtk::Box) -> gtk::ScrolledWindow {
    // Use the natural height of nested code and output panels, up to their
    // own scroll limits. The default viewport squeezes them to their minimum.
    let viewport = gtk::Viewport::builder()
        .vscroll_policy(gtk::ScrollablePolicy::Natural)
        .child(timeline)
        .build();
    scroller(&viewport)
}

fn snippet_scroller(content: &impl IsA<gtk::Widget>) -> gtk::ScrolledWindow {
    gtk::ScrolledWindow::builder()
        .hexpand(true)
        .propagate_natural_height(true)
        .max_content_height(480)
        .child(content)
        .build()
}

fn set_status(label: &gtk::Label, value: &str, error: bool) {
    label.set_text(value);
    if error {
        label.add_css_class("coding-error");
    } else {
        label.remove_css_class("coding-error");
    }
    label.set_visible(!value.is_empty());
}

// Sequence numbers are page-relative. In-progress replies can also grow in place.
fn same_content(old: &Entry, new: &Entry) -> bool {
    old.id == new.id
        && old.kind == new.kind
        && old.text == new.text
        && old.work.as_ref().map(|work| &work.paths) == new.work.as_ref().map(|work| &work.paths)
}

fn entry_widget(app: &Rc<Desktop>, entry: &Entry) -> gtk::Box {
    let panel = gtk::Box::new(gtk::Orientation::Vertical, 7);
    panel.add_css_class("conversation-entry");
    if entry.prompt() {
        panel.add_css_class("conversation-prompt");
        panel.set_halign(gtk::Align::End);
        panel.set_margin_start(55);
    } else if !entry.reply() {
        let heading = text(&entry.kind);
        heading.add_css_class("row-title");
        heading.set_tooltip_text(Some(&format!("#{} · {}", entry.sequence, entry.at)));
        panel.append(&heading);
    }
    if entry.prompt() {
        let message = text(entry.content());
        message.set_natural_wrap_mode(gtk::NaturalWrapMode::None);
        message.set_selectable(true);
        let bubble_row = gtk::Box::new(gtk::Orientation::Horizontal, 3);
        bubble_row.append(&message);
        panel.append(
            &adw::Clamp::builder()
                .maximum_size(546)
                .tightening_threshold(546)
                .child(&bubble_row)
                .build(),
        );
    } else {
        reply::append_entry_content(&panel, entry, Some(app.opener(None)));
    }
    panel
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reuses_only_unchanged_transcript_content() {
        let item = |id: &str, text: &str, at: &str| Entry {
            id: Some(id.into()),
            sequence: 1,
            kind: "result".into(),
            at: at.into(),
            text: text.into(),
            work: None,
        };
        let first = item("a", "one", "now");
        assert!(same_content(&first, &item("a", "one", "later")));
        assert!(!same_content(&first, &item("a", "one more", "later")));
        assert!(!same_content(&first, &item("b", "one", "later")));
    }

    #[test]
    fn preserves_paging_cursor_and_lifecycle() {
        assert_eq!(
            page_path("instances", Some("ended"), Some("a+b/=")),
            "instances?limit=50&lifecycle=ended&cursor=a%2Bb%2F%3D"
        );
    }

    #[gtk::test]
    #[ignore = "requires a GTK display"]
    fn refresh_follows_a_deleted_thread_without_reopening_a_healthy_one() {
        use jet_client::{api::Reference, coding::directory::Host};

        adw::init().unwrap();
        let application = adw::Application::builder()
            .flags(gtk::gio::ApplicationFlags::NON_UNIQUE)
            .build();
        application
            .register(None::<&gtk::gio::Cancellable>)
            .unwrap();
        let runtime = tokio::runtime::Runtime::new().unwrap();
        let app = Desktop::new(
            &application,
            runtime.handle().clone(),
            Connection {
                path: PathBuf::from("test.toml"),
                thread: None,
            },
        );
        let page = |ids: &[&str]| Fleet {
            hosts: vec![Host {
                id: "host".into(),
                label: "Host".into(),
                address: "localhost".into(),
                transport: "local".into(),
                tool: "Codex".into(),
                offline: false,
            }],
            items: ids
                .iter()
                .map(|id| Instance {
                    id: id.to_string(),
                    label: id.to_string(),
                    target: Reference {
                        id: "host".into(),
                        label: None,
                    },
                    workspace: "/project".into(),
                    tool_name: "Codex".into(),
                    model: String::new(),
                    effort: String::new(),
                    waiting_for_decision: false,
                    status: "idle".into(),
                    reachability: "reachable".into(),
                })
                .collect(),
        };
        let first = page(&["old"]);
        app.open_instance(first.items[0].clone());
        app.apply_fleet(first, false);
        let generation = app.transcript_request.generation.get();
        app.apply_fleet(page(&["new", "old"]), true);
        assert_eq!(app.thread_id().as_deref(), Some("old"));
        assert_eq!(app.transcript_request.generation.get(), generation);
        app.apply_fleet(page(&["new"]), true);
        assert_eq!(app.thread_id().as_deref(), Some("new"));
        assert!(app.instance_title.text().ends_with("new"));
        app.apply_fleet(page(&[]), false);
        assert!(app.thread_id().is_none());
        assert_eq!(app.instance_title.text(), "Jet");
        app.window.close();
    }

    #[gtk::test]
    #[ignore = "requires a GTK display"]
    fn long_transcripts_preserve_snippet_height() {
        let timeline = gtk::Box::new(gtk::Orientation::Vertical, 10);
        timeline.append(&text(&"Earlier reply\n".repeat(60)));
        let snippets = [1, 12, 100].map(|lines| {
            let markdown = format!("~~~\n{}~~~", "let value = 42;\n".repeat(lines));
            reply::append_reply(&timeline, &markdown, &[], None);
            timeline.last_child().unwrap()
        });
        let scroll = transcript_scroller(&timeline);
        scroll.allocate(640, 360, -1, None);
        for snippet in &snippets {
            let (_, natural, _, _) = snippet.measure(gtk::Orientation::Vertical, 640);
            assert_eq!(snippet.allocated_height(), natural);
        }
        assert!(snippets[0].allocated_height() < snippets[1].allocated_height());
        assert!(snippets[1].allocated_height() < snippets[2].allocated_height());
    }
}
