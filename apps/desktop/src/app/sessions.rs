use super::*;
use jet_client::{coding::sessions, ssh::SshConnection};

fn dialog(parent: &adw::ApplicationWindow, title: &str) -> (gtk::Window, gtk::Box) {
    let window = gtk::Window::builder()
        .title(title)
        .transient_for(parent)
        .modal(true)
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
