use super::*;
use jet_client::api::Panel;
use uuid::Uuid;

pub(super) struct Dock {
    pub split: gtk::Paned,
    pub button: gtk::Button,
    body: gtk::Box,
    thread: Cell<Option<Uuid>>,
    request: Request,
}

impl Dock {
    pub fn new() -> Self {
        let button = inbox::icon_button("utilities-terminal-symbolic", "Toggle terminal (Ctrl+`)");
        button.set_visible(false);
        let split = gtk::Paned::new(gtk::Orientation::Vertical);
        split.set_shrink_start_child(false);
        split.set_shrink_end_child(false);
        split.set_resize_end_child(false);
        split.set_wide_handle(true);
        let body = gtk::Box::new(gtk::Orientation::Vertical, 0);
        body.set_height_request(140);
        body.set_visible(false);
        split.set_end_child(Some(&body));
        Self {
            split,
            button,
            body,
            thread: Cell::default(),
            request: Request::default(),
        }
    }

    fn bind(&self, thread: Option<Uuid>) {
        if self.thread.replace(thread) != thread {
            self.request.cancel();
            self.hide();
            clear(&self.body);
        }
        self.button.set_visible(thread.is_some());
    }

    fn hide(&self) {
        self.body.set_visible(false);
        pane_button(&self.button, false);
    }
}

impl Desktop {
    pub(super) fn wire_terminal(self: &Rc<Self>) {
        self.on_click(&self.terminal.button, Self::toggle_terminal);
        let keys = gtk::EventControllerKey::new();
        keys.set_propagation_phase(gtk::PropagationPhase::Capture);
        let weak = Rc::downgrade(self);
        keys.connect_key_pressed(move |_, key, _, modifiers| {
            if key == gtk::gdk::Key::grave
                && modifiers.contains(gtk::gdk::ModifierType::CONTROL_MASK)
                && let Some(app) = weak.upgrade()
                && app.terminal.thread.get().is_some()
            {
                app.toggle_terminal();
                return gtk::glib::Propagation::Stop;
            }
            gtk::glib::Propagation::Proceed
        });
        self.window.add_controller(keys);
    }

    pub(super) fn sync_terminal(&self) {
        let fleet = self.fleet.borrow();
        let id = self.selected.borrow().as_ref().and_then(|thread| {
            let host = fleet
                .hosts
                .iter()
                .find(|host| host.id == thread.target.id)?;
            if host.offline || !host.direct {
                return None;
            }
            thread.id.parse().ok()
        });
        self.terminal.bind(id);
    }

    fn toggle_terminal(self: &Rc<Self>) {
        let dock = &self.terminal;
        let Some(thread) = dock.thread.get() else {
            return;
        };
        if dock.body.is_visible() {
            dock.hide();
            self.focus_editor();
            return;
        }
        if !dock.split.is_position_set() {
            dock.split.set_position(dock.split.height() * 2 / 3);
        }
        dock.body.set_visible(true);
        pane_button(&dock.button, true);
        if let Some(view) = dock
            .body
            .first_child()
            .filter(|child| !child.is::<gtk::Label>())
        {
            view.grab_focus();
        } else {
            clear(&dock.body);
            self.load_panel(&dock.body, Panel::Terminal(thread), |app| {
                &app.terminal.request
            });
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[gtk::test]
    #[ignore = "requires GTK"]
    fn hiding_keeps_the_shell_until_the_thread_changes() {
        adw::init().unwrap();
        let dock = Dock::new();
        let id = Uuid::new_v4();
        dock.bind(Some(id));
        assert!(dock.button.is_visible());
        dock.body.append(&text("shell"));
        dock.body.set_visible(true);
        dock.hide();
        dock.bind(Some(id));
        assert!(dock.body.first_child().is_some());
        dock.bind(Some(Uuid::new_v4()));
        assert!(dock.body.first_child().is_none());
        assert!(!dock.body.is_visible());
        dock.bind(None);
        assert!(!dock.button.is_visible());
    }
}
