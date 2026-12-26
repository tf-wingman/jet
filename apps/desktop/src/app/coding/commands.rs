use super::*;
use jet_client::coding::commands::{COMMANDS, CommandResult};

type Choice = (&'static str, &'static str);

pub(super) fn exact(text: &str) -> Option<Choice> {
    let head = text.split(char::is_whitespace).next()?;
    COMMANDS.into_iter().find(|(name, _)| *name == head)
}

pub(super) fn prefix(text: &str) -> Option<Choice> {
    COMMANDS
        .into_iter()
        .find(|(name, _)| !text.is_empty() && name.starts_with(text))
}

impl Desktop {
    pub(super) fn wire_commands(self: &Rc<Self>) {
        let panel = gtk::Box::new(gtk::Orientation::Vertical, 3);
        let popup = inbox::popover(&panel);
        for (command, hint) in COMMANDS {
            let button = gtk::Button::with_label(&format!("{command}   ·   {hint}"));
            button.add_css_class("flat");
            if let Some(label) = button.child().and_downcast::<gtk::Label>() {
                label.set_xalign(0.);
            }
            panel.append(&button);
            self.on_click(&button, move |app| {
                app.coding.commands.popdown();
                app.insert_command(command);
            });
        }
        self.coding.commands.set_popover(Some(&popup));
        let keys = gtk::EventControllerKey::new();
        keys.set_propagation_phase(gtk::PropagationPhase::Capture);
        let weak = Rc::downgrade(self);
        keys.connect_key_pressed(move |_, key, _, modifiers| {
            use gtk::{
                gdk::{Key, ModifierType},
                glib::Propagation,
            };
            let Some(app) = weak.upgrade() else {
                return Propagation::Proceed;
            };
            match key {
                Key::Tab if modifiers.is_empty() && app.coding.commands.is_sensitive() => {
                    if let Some((command, _)) = prefix(&app.coding.message()) {
                        app.insert_command(command);
                        return Propagation::Stop;
                    }
                }
                Key::Return | Key::KP_Enter
                    if app.coding.send.is_sensitive()
                        && (modifiers.contains(ModifierType::CONTROL_MASK)
                            || modifiers.is_empty() && exact(&app.coding.message()).is_some()) =>
                {
                    app.send_input();
                    return Propagation::Stop;
                }
                _ => {}
            }
            Propagation::Proceed
        });
        self.coding.input.add_controller(keys);
    }

    fn insert_command(&self, name: &str) {
        let value = self.coding.message();
        if value.is_empty() || prefix(&value).is_some() {
            let buf = self.coding.input.buffer();
            buf.set_text(&format!("{name} "));
            buf.place_cursor(&buf.end_iter());
            self.focus_editor();
        }
    }

    pub(super) fn run_command(self: &Rc<Self>, target: Target) {
        let mut drafts = self.coding.drafts.borrow_mut();
        let draft = drafts.entry(target.clone()).or_default();
        let input = ThreadCommand::parse(&draft.text, !draft.attachments.is_empty());
        let command = match input {
            Ok(Some(command)) => command,
            Ok(None) => return,
            Err(error) => {
                draft.error = Some(error.to_string());
                drop(drafts);
                self.render_composer();
                return;
            }
        };
        if command.name == "compact"
            && self
                .coding
                .state
                .borrow()
                .as_ref()
                .and_then(CodingState::working)
                .is_some()
        {
            draft.error = Some("Wait for the turn to finish before compacting.".into());
            drop(drafts);
            self.render_composer();
            return;
        }
        let command = draft
            .command
            .take()
            .filter(|last| last.name == command.name && last.text == command.text)
            .unwrap_or(command);
        draft.command = Some(command.clone());
        draft.error = None;
        draft.sending = true;
        drop(drafts);
        self.render_composer();
        let instance = target.instance.clone();
        let job = self
            .runtime
            .spawn(async move { command.run(&instance).await });
        let weak = Rc::downgrade(self);
        gtk::glib::spawn_future_local(async move {
            let result = job.await.map_err(anyhow::Error::from).and_then(|r| r);
            if let Some(app) = weak.upgrade() {
                app.finish_command(target, result);
            }
        });
    }

    fn finish_command(self: &Rc<Self>, target: Target, result: Result<CommandResult>) {
        let current = self.target().as_ref() == Some(&target);
        let mut drafts = self.coding.drafts.borrow_mut();
        let draft = drafts.entry(target).or_default();
        draft.sending = false;
        if let Err(error) = &result {
            if error
                .downcast_ref::<ApiFailure>()
                .is_some_and(|e| (400..500).contains(&e.status))
            {
                draft.command = None;
            }
            draft.error = Some(format!("{error:#}"));
        } else {
            *draft = Draft::default();
        }
        drop(drafts);
        if current {
            if result.is_ok() {
                self.coding.input.buffer().set_text("");
            }
            match result {
                Ok(CommandResult::Side { answer }) => self.show_side_answer(answer),
                Ok(CommandResult::Fork { instance }) => {
                    self.open_instance(*instance);
                    self.refresh_fleet();
                }
                Ok(CommandResult::Notice { message }) => {
                    if let Some(key) = self.target() {
                        self.coding
                            .drafts
                            .borrow_mut()
                            .entry(key)
                            .or_default()
                            .notice = Some(message);
                    }
                    self.refresh_coding();
                    self.refresh_transcript();
                }
                Err(_) => self.focus_editor(),
            }
            self.render_composer();
        }
        self.refresh_draft_rows();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[gtk::test]
    #[ignore = "requires a GTK display"]
    fn commands_preserve_private_drafts_and_scope_replies_to_the_open_thread() {
        use jet_client::{
            api::Reference,
            coding::{commands::ContextUsage, directory::Host},
        };
        adw::init().unwrap();
        let application = adw::Application::builder()
            .application_id("org.jet.Jet.CommandTest")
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
        let local = Reference {
            id: "session".into(),
            label: None,
        };
        app.client.replace(Some(ServiceClient::local().unwrap()));
        app.meta.replace(Some(Meta {
            service: "jet".into(),
            deployment: local.clone(),
            api_major: 1,
            server_time: String::new(),
            capabilities: vec![],
            connectors: vec![],
        }));
        let thread = Instance {
            id: "original".into(),
            label: "Work".into(),
            target: local,
            workspace: "/project".into(),
            tool_name: "Codex".into(),
            model: String::new(),
            effort: String::new(),
            waiting_for_decision: false,
            status: "idle".into(),
            reachability: "reachable".into(),
        };
        app.fleet.replace(Fleet {
            hosts: vec![Host {
                id: "session".into(),
                label: "Home".into(),
                address: "dev@box".into(),
                transport: "ssh".into(),
                tool: "Codex".into(),
                offline: false,
                direct: true,
            }],
            items: vec![thread.clone()],
        });
        app.selected.replace(Some(thread.clone()));
        app.transcript.replace(Some(Transcript {
            items: vec![],
            context: Some(ContextUsage {
                used: 10,
                limit: Some(100),
            }),
            previous_cursor: None,
            next_cursor: None,
        }));
        let original = app.target().unwrap();
        let buf = app.coding.input.buffer();
        buf.set_text("draft");
        app.insert_command("/fork");
        assert_eq!(app.coding.message(), "draft");
        assert_eq!(app.coding.role.text(), "dev@box · SSH");
        assert_eq!(app.coding.context.text(), "Context 10%");
        buf.set_text("/b");
        app.insert_command("/btw");
        assert_eq!(app.coding.message(), "/btw ");
        app.send_input();
        assert!(app.coding.status.text().contains("question"));
        buf.set_text("/btw why?");
        assert!(app.coding.send.is_sensitive());
        app.finish_command(
            original.clone(),
            Ok(CommandResult::Side {
                answer: "**Because**".into(),
            }),
        );
        assert!(app.preview.split.shows_sidebar());
        assert!(app.coding.message().is_empty());
        assert!(app.transcript.borrow().as_ref().unwrap().items.is_empty());
        app.preview.reset();
        app.selected.replace(Some(Instance {
            id: "other".into(),
            ..thread
        }));
        buf.set_text("different");
        app.finish_command(
            original,
            Ok(CommandResult::Side {
                answer: "late".into(),
            }),
        );
        assert!(!app.preview.split.shows_sidebar());
        assert_eq!(app.coding.message(), "different");
        app.window.close();
    }

    #[test]
    fn only_a_whole_command_takes_enter() {
        assert!(prefix("/b").is_some());
        assert!(exact("/b").is_none());
        assert_eq!(exact("/btw why?").unwrap().0, "/btw");
        assert_eq!(exact("/fork ").unwrap().0, "/fork");
        assert!(exact("/compact/file").is_none());
        assert!(prefix("").is_none());
        assert!(exact(" /fork").is_none());
    }
}
