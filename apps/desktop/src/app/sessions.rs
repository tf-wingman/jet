use super::*;
use jet_client::{
    coding::{ConnectionOption, sessions},
    ssh::SshConnection,
};

fn dialog(parent: &adw::ApplicationWindow, title: &str) -> (gtk::Window, gtk::Box) {
    let window = gtk::Window::builder()
        .title(title)
        .transient_for(parent)
        .modal(true)
        .resizable(false)
        .default_width(460)
        .build();
    window.add_css_class("coding");
    let body = column(10);
    body.add_css_class("host-form");
    let scroll = scroller(&body);
    scroll.set_max_content_height(620);
    scroll.set_propagate_natural_height(true);
    window.set_child(Some(&scroll));
    (window, body)
}

fn field(panel: &gtk::Box, label: &str, hint: &str) -> gtk::Entry {
    let entry = gtk::Entry::builder()
        .placeholder_text(hint)
        .activates_default(true)
        .build();
    panel.append(&field_label(label, &entry));
    panel.append(&entry);
    entry
}

fn footer(dialog: &gtk::Window, body: &gtk::Box, title: &str) -> (gtk::Label, gtk::Button) {
    let status = text("");
    status.set_visible(false);
    let cancel = gtk::Button::with_label("Close");
    let submit = gtk::Button::with_label(title);
    submit.add_css_class("suggested-action");
    let bar = buttons(&[&cancel, &submit]);
    bar.set_margin_top(6);
    bar.set_halign(gtk::Align::End);
    body.append(&status);
    body.append(&bar);
    dialog.set_default_widget(Some(&submit));
    let weak = dialog.downgrade();
    cancel.connect_clicked(move |_| {
        if let Some(window) = weak.upgrade() {
            window.close();
        }
    });
    (status, submit)
}

impl Desktop {
    pub(super) fn add_host(self: &Rc<Self>) {
        let Some(tools) = self
            .meta
            .borrow()
            .as_ref()
            .map(|meta| meta.connectors.clone())
            .filter(|tools| !tools.is_empty())
        else {
            set_status(
                &self.fleet_status,
                "Connect to Jet to load available tools.",
                true,
            );
            return;
        };
        self.inbox.close_settings();
        let (window, body) = dialog(&self.window, "Add session");
        let modes = gtk::Box::new(gtk::Orientation::Horizontal, 0);
        modes.add_css_class("linked");
        modes.set_homogeneous(true);
        body.append(&modes);
        let hint = text("");
        hint.add_css_class("muted");
        hint.set_margin_bottom(6);
        body.append(&hint);
        let pairing = gtk::Box::new(gtk::Orientation::Vertical, 8);
        let code = field(&pairing, "Pairing code", "Paste the one-use code");
        code.set_visibility(false);
        let device = field(&pairing, "Device name", "e.g. Work laptop");
        body.append(&pairing);
        let address = gtk::Box::new(gtk::Orientation::Vertical, 8);
        let alias = gtk::Entry::builder()
            .placeholder_text("user@host or SSH alias")
            .build();
        let ssh_label = field_label("SSH host or alias", &alias);
        address.append(&ssh_label);
        address.append(&alias);
        body.append(&address);
        let direct = gtk::Box::new(gtk::Orientation::Vertical, 8);
        let provider = creation::dropdown(
            &direct,
            "Coding tool",
            tools.iter().map(|tool| tool.name.clone()),
        );
        let name = field(&direct, "Session label", "Optional");
        let network = gtk::Box::new(gtk::Orientation::Vertical, 8);
        let port = field(&network, "Server port", "");
        let auth = gtk::Box::new(gtk::Orientation::Vertical, 8);
        let secret = field(&auth, "Local password file", "/path/to/password");
        direct.append(&network);
        direct.append(&auth);
        body.append(&direct);
        let update = {
            let port = port.clone();
            let secret = secret.clone();
            let tools = tools.clone();
            move |picker: &gtk::DropDown| {
                let Some(tool) = tools.get(picker.selected() as usize) else {
                    return;
                };
                network.set_visible(tool.default_port.is_some());
                port.set_text(&tool.default_port.map(|p| p.to_string()).unwrap_or_default());
                auth.set_visible(tool.password_required);
                secret.set_text("");
            }
        };
        update(&provider);
        provider.connect_selected_notify(update);
        let (status, save) = footer(&window, &body, "Connect");
        let local = gtk::ToggleButton::with_label("Local");
        let ssh = gtk::ToggleButton::with_label("SSH");
        let pair = gtk::ToggleButton::with_label("Pair");
        ssh.set_group(Some(&local));
        pair.set_group(Some(&local));
        for (button, description, show_ssh, paired) in [
            (
                &local,
                "Open this account’s existing threads on this computer.",
                false,
                false,
            ),
            (
                &ssh,
                "Use your SSH configuration to reach the coding tool directly.",
                true,
                false,
            ),
            (
                &pair,
                "Get a code from the session’s Access settings. Jet chooses Local, SSH or Jet Server automatically.",
                true,
                true,
            ),
        ] {
            modes.append(button);
            let (direct, address, pairing) = (direct.clone(), address.clone(), pairing.clone());
            let (hint, ssh_label, status) = (hint.clone(), ssh_label.clone(), status.clone());
            let save = save.downgrade();
            button.connect_toggled(move |button| {
                if !button.is_active() {
                    return;
                }
                set_status(&status, "", false);
                hint.set_text(description);
                direct.set_visible(!paired);
                address.set_visible(show_ssh);
                pairing.set_visible(paired);
                ssh_label.set_text(if paired {
                    "SSH alias · optional"
                } else {
                    "SSH host or alias"
                });
                if let Some(save) = save.upgrade() {
                    save.set_label(if paired { "Pair session" } else { "Connect" });
                }
            });
        }
        local.set_active(true);
        let dialog = window.downgrade();
        self.on_click(&save, {
            let save = save.downgrade();
            move |app| {
                let Some(save) = save.upgrade() else { return };
                let Some(client) = app.client.borrow().clone() else {
                    return;
                };
                let Some(choice) = tools.get(provider.selected() as usize) else {
                    return;
                };
                let host = alias.text().to_string();
                let connection = if pair.is_active() {
                    None
                } else if local.is_active() {
                    Some(SshConnection::local(
                        &name.text(),
                        choice,
                        &port.text(),
                        &secret.text(),
                    ))
                } else {
                    Some(SshConnection::from_fields(
                        &name.text(),
                        &host,
                        choice,
                        &port.text(),
                        &secret.text(),
                    ))
                };
                let (ticket, device) = (code.text().to_string(), device.text().to_string());
                save.set_sensitive(false);
                set_status(&status, "Connecting…", false);
                let dialog = dialog.clone();
                let status = status.clone();
                app.start(
                    |app| &app.add_host_request,
                    async move {
                        match connection {
                            Some(settings) => settings?.save().await,
                            None => sessions::pair(&client, &ticket, &device, &host).await,
                        }
                    },
                    move |app, result| {
                        save.set_sensitive(true);
                        match result {
                            Ok(_) => {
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
        window.present();
    }
}

impl Desktop {
    pub(super) fn session_access(self: &Rc<Self>, id: String) {
        let Some(client) = self.client.borrow().clone() else {
            return;
        };
        self.start(
            |app| &app.add_host_request,
            async move {
                sessions::list(&client)
                    .await?
                    .into_iter()
                    .find(|s| s.id == id)
                    .context("This session is no longer available.")
            },
            |app, result| match result {
                Ok(session) => app.access_window(session),
                Err(error) => set_status(&app.fleet_status, &error.to_string(), true),
            },
        );
    }

    fn access_window(self: &Rc<Self>, session: ConnectionOption) {
        let (window, body) = dialog(&self.window, "Session access");
        let title = text(&session.name());
        title.add_css_class("title-3");
        body.append(&title);
        let identifier = text(session.session_id.as_deref().unwrap_or(&session.id));
        identifier.set_selectable(true);
        identifier.add_css_class("muted");
        body.append(&identifier);
        if session.transport == "ssh" {
            body.append(&text("Connected directly over SSH. For automatic routing, open this session on its host and create a pairing code. Then choose Add session → Pair here."));
            window.present();
            return;
        }
        let owner = session.transport == "local";
        let ssh = if owner {
            None
        } else {
            let entry = field(&body, "SSH alias · optional", "user@host or SSH alias");
            entry.set_text(session.ssh_host.as_deref().unwrap_or_default());
            Some(entry)
        };
        let servers = field(&body, "Jet Servers · optional", "https://relay.example.org");
        servers.set_text(&session.servers.join(", "));
        let hint = text(
            "Separate addresses with commas. Jet tries this computer first, then SSH, then servers in order.",
        );
        hint.add_css_class("muted");
        body.append(&hint);
        let devices = gtk::Box::new(gtk::Orientation::Vertical, 8);
        if owner {
            body.append(&gtk::Separator::new(gtk::Orientation::Horizontal));
            body.append(&devices);
            self.load_devices(&devices, session.id.clone(), None);
            let weak = devices.downgrade();
            servers.connect_changed(move |_| {
                if let Some(panel) = weak.upgrade() {
                    clear(&panel);
                    panel.append(&text(
                        "Save routes to manage devices. Saving cancels any unused code.",
                    ));
                }
            });
        }
        let (status, save) = footer(&window, &body, "Save routes");
        let form = body.downgrade();
        save.set_sensitive(false);
        for entry in std::iter::once(&servers).chain(ssh.iter()) {
            let save = save.downgrade();
            entry.connect_changed(move |_| {
                if let Some(save) = save.upgrade() {
                    save.set_sensitive(true);
                }
            });
        }
        self.on_click(&save, {
            let save = save.downgrade();
            move |app| {
                let Some(save) = save.upgrade() else {
                    return;
                };
                let Some(client) = app.client.borrow().clone() else {
                    return;
                };
                let alias = ssh
                    .as_ref()
                    .map(|entry| entry.text().to_string())
                    .unwrap_or_default();
                let urls = servers.text().to_string();
                let id = session.id.clone();
                let status = status.clone();
                let devices = devices.clone();
                let title = title.clone();
                let Some(form) = form.upgrade() else {
                    return;
                };
                form.set_sensitive(false);
                set_status(&status, "Saving…", false);
                app.start(
                    |app| &app.add_host_request,
                    async move { sessions::save_routes(&client, &id, &urls, &alias).await },
                    move |app, result| {
                        form.set_sensitive(true);
                        save.set_sensitive(result.is_err());
                        match result {
                            Ok(saved) => {
                                title.set_text(&saved.name());
                                set_status(&status, "Routes saved.", false);
                                if owner {
                                    app.load_devices(&devices, saved.id, None);
                                }
                                app.refresh_fleet();
                            }
                            Err(error) => set_status(&status, &error.to_string(), true),
                        }
                    },
                );
            }
        });
        window.present();
    }

    fn load_devices(
        self: &Rc<Self>,
        panel: &gtk::Box,
        id: String,
        invitation: Option<sessions::Invitation>,
    ) {
        let Some(client) = self.client.borrow().clone() else {
            return;
        };
        let loading = text("Checking access…");
        loading.set_visible(panel.first_child().is_none());
        panel.append(&loading);
        let worker = self.runtime.spawn(async move {
            let result = sessions::access(&client, &id).await;
            (id, result)
        });
        let app = Rc::downgrade(self);
        let weak = panel.downgrade();
        gtk::glib::spawn_future_local(async move {
            let result = worker.await;
            let (Some(app), Some(panel)) = (app.upgrade(), weak.upgrade()) else {
                return;
            };
            if loading.parent().is_none() || panel.last_child() != Some(loading.clone().upcast()) {
                return;
            }
            let (id, access) = match result {
                Ok((id, Ok(access))) => (id, access),
                Ok((_, Err(error))) => return set_status(&loading, &error.to_string(), true),
                Err(error) => return set_status(&loading, &error.to_string(), true),
            };
            clear(&panel);
            let header = text("Paired devices");
            header.add_css_class("heading");
            panel.append(&header);
            if !access.online.is_empty() {
                let online = text(&format!("Connected · {}", access.online.join(", ")));
                online.add_css_class("coding-added");
                panel.append(&online);
            }
            if access.devices.is_empty() {
                let note = text("A paired device can read and control this session.");
                note.add_css_class("muted");
                panel.append(&note);
            }
            for device in access.devices {
                app.device_row(&panel, &id, &device.name, device.id, "Revoke");
            }
            if let Some(pending) = access.pending {
                let active = invitation.filter(|ticket| ticket.device == pending);
                let label = active.as_ref().map_or_else(
                    || "Unused pairing code".to_owned(),
                    |code| format!("One-use code · {} min", code.expires_in / 60),
                );
                app.device_row(&panel, &id, &label, pending, "Cancel code");
                if let Some(ticket) = &active {
                    let copy = gtk::Button::with_label("Copy pairing code");
                    let code = ticket.code.clone();
                    copy.connect_clicked(move |button| {
                        button.clipboard().set_text(&code);
                        button.set_label("Copied");
                    });
                    panel.append(&copy);
                }
                let weak = Rc::downgrade(&app);
                let panel = panel.downgrade();
                gtk::glib::timeout_add_seconds_local_once(5, move || {
                    if let (Some(app), Some(panel)) = (weak.upgrade(), panel.upgrade())
                        && header.parent().is_some()
                        && panel.is_mapped()
                        && panel.is_sensitive()
                    {
                        app.load_devices(&panel, id, active);
                    }
                });
            } else {
                let invite = gtk::Button::with_label("Create pairing code");
                panel.append(&invite);
                let weak = panel.downgrade();
                app.on_click(&invite, move |app| {
                    if let Some(panel) = weak.upgrade() {
                        app.change_access(&panel, id.clone(), None);
                    }
                });
            }
        });
    }

    fn device_row(
        self: &Rc<Self>,
        panel: &gtk::Box,
        id: &str,
        label: &str,
        device: String,
        action: &str,
    ) {
        let row = gtk::Box::new(gtk::Orientation::Horizontal, 6);
        let name = text(label);
        name.set_hexpand(true);
        row.append(&name);
        let revoke = gtk::Button::with_label(action);
        revoke.add_css_class("flat");
        row.append(&revoke);
        panel.append(&row);
        let panel = panel.downgrade();
        let id = id.to_owned();
        self.on_click(&revoke, move |app| {
            if let Some(panel) = panel.upgrade() {
                app.change_access(&panel, id.clone(), Some(device.clone()));
            }
        });
    }

    fn change_access(self: &Rc<Self>, panel: &gtk::Box, id: String, device: Option<String>) {
        let Some(client) = self.client.borrow().clone() else {
            return;
        };
        let session = id.clone();
        let Some(form) = panel.parent() else {
            return;
        };
        form.set_sensitive(false);
        let panel = panel.downgrade();
        self.start(
            |app| &app.add_host_request,
            async move {
                match device {
                    Some(key) => sessions::revoke(&client, &session, &key)
                        .await
                        .map(|_| None),
                    None => sessions::invite(&client, &session).await.map(Some),
                }
            },
            move |app, result| {
                let Some(panel) = panel.upgrade() else {
                    return;
                };
                form.set_sensitive(true);
                match result {
                    Ok(invite) => app.load_devices(&panel, id, invite),
                    Err(error) => {
                        let message = text(&error.to_string());
                        message.add_css_class("coding-error");
                        panel.append(&message);
                    }
                }
            },
        );
    }
}
