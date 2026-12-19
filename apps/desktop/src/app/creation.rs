use super::settings::ModelFields;
use super::*;
use jet_client::{
    api::ApiFailure,
    coding::{ConnectionCatalog, InstanceDraft, Selection},
};
use uuid::Uuid;

struct Form {
    dialog: gtk::Window,
    create: gtk::Button,
    cancel: gtk::Button,
    fields: gtk::Box,
    status: gtk::Label,
    label: gtk::Entry,
    workspace: gtk::Entry,
    target: gtk::DropDown,
    catalog: ConnectionCatalog,
    models: Rc<ModelFields>,
    owner: ServiceClient,
    deployment: String,
    pending: RefCell<Option<(Uuid, InstanceDraft)>>,
    sending: Cell<bool>,
}

impl Desktop {
    pub(super) fn create_instance(self: &Rc<Self>) {
        let target = self
            .selected
            .borrow()
            .as_ref()
            .map(|item| item.target.id.clone());
        self.create_on(target);
    }

    pub(super) fn create_on(self: &Rc<Self>, target: Option<String>) {
        let (Some(client), Some(meta)) = (self.client.borrow().clone(), self.meta.borrow().clone())
        else {
            return;
        };
        self.new_instance.set_sensitive(false);
        let owner = client.clone();
        let job = self
            .runtime
            .spawn(async move { ConnectionCatalog::load(&client).await });
        let app = Rc::downgrade(self);
        gtk::glib::spawn_future_local(async move {
            let result = job
                .await
                .map_err(anyhow::Error::from)
                .and_then(|result| result);
            let Some(app) = app.upgrade() else { return };
            if !app.on_deployment(&owner, &meta.deployment.id) {
                return;
            }
            app.new_instance.set_sensitive(true);
            match result {
                Ok(catalog) if catalog.targets.is_empty() => app.add_host(),
                Ok(mut catalog) => {
                    catalog
                        .targets
                        .sort_by_key(|option| Some(&option.id) != target.as_ref());
                    Form::present(&app, catalog, owner, meta.deployment.id)
                }
                Err(error) => set_status(
                    &app.fleet_status,
                    &format!("Loading connections · {error:#}"),
                    true,
                ),
            }
        });
    }

    fn on_deployment(&self, client: &ServiceClient, deployment: &str) -> bool {
        self.client
            .borrow()
            .as_ref()
            .is_some_and(|current| current.base == client.base)
            && self
                .meta
                .borrow()
                .as_ref()
                .is_some_and(|meta| meta.deployment.id == deployment)
    }
}

impl Form {
    fn present(
        app: &Rc<Desktop>,
        catalog: ConnectionCatalog,
        owner: ServiceClient,
        deployment: String,
    ) {
        let dialog = gtk::Window::builder()
            .title("New thread")
            .transient_for(&app.window)
            .modal(true)
            .default_width(495)
            .build();
        dialog.add_css_class("coding");
        let cancel = gtk::Button::with_label("Cancel");
        let create = gtk::Button::with_label("Create thread");
        create.add_css_class("suggested-action");
        dialog.set_default_widget(Some(&create));

        let body = column(8);
        body.add_css_class("host-form");
        let fields = gtk::Box::new(gtk::Orientation::Vertical, 8);
        let label = gtk::Entry::builder()
            .placeholder_text("What are you working on?")
            .build();
        let workspace = gtk::Entry::builder()
            .placeholder_text("/path/to/workspace")
            .build();
        let target = dropdown(
            &fields,
            "Destination",
            catalog.targets.iter().map(|target| target.name()),
        );
        fields.append(&field_label("Thread name", &label));
        fields.append(&label);
        fields.append(&field_label("Project directory", &workspace));
        fields.append(&workspace);
        let models = ModelFields::new(&fields);
        let status = text("");
        body.append(&fields);
        body.append(&status);
        body.append(&buttons(&[&cancel, &create]));
        dialog.set_child(Some(&body));

        let form = Rc::new(Self {
            dialog,
            create,
            cancel,
            fields,
            status,
            label,
            workspace,
            target,
            catalog,
            models,
            owner,
            deployment,
            pending: RefCell::default(),
            sending: Cell::new(false),
        });
        form.update_models();
        let weak = Rc::downgrade(&form);
        form.target.connect_selected_notify(move |_| {
            if let Some(form) = weak.upgrade() {
                form.update_models();
            }
        });
        let window = form.dialog.downgrade();
        form.cancel.connect_clicked(move |_| {
            if let Some(window) = window.upgrade() {
                window.close()
            }
        });
        let weak_app = Rc::downgrade(app);
        let form_state = form.clone();
        let handler = form.create.connect_clicked(move |_| {
            if let Some(app) = weak_app.upgrade() {
                form_state.submit(&app)
            }
        });
        let handler = RefCell::new(Some(handler));
        let button = form.create.downgrade();
        let form_state = Rc::downgrade(&form);
        form.dialog.connect_close_request(move |_| {
            if form_state.upgrade().is_some_and(|form| form.sending.get()) {
                return gtk::glib::Propagation::Stop;
            }
            if let (Some(button), Some(handler)) = (button.upgrade(), handler.take()) {
                button.disconnect(handler);
            }
            gtk::glib::Propagation::Proceed
        });
        let keys = gtk::EventControllerKey::new();
        let window = form.dialog.downgrade();
        keys.connect_key_pressed(move |_, key, _, _| {
            if key == gtk::gdk::Key::Escape
                && let Some(window) = window.upgrade()
            {
                window.close();
                return gtk::glib::Propagation::Stop;
            }
            gtk::glib::Propagation::Proceed
        });
        form.dialog.add_controller(keys);
        form.dialog.present();
    }

    fn update_models(&self) {
        if let Some(target) = self.catalog.targets.get(self.target.selected() as usize) {
            self.models
                .set(target.models.clone(), &Selection::default());
        }
    }

    fn draft(&self) -> Option<InstanceDraft> {
        let target = self.catalog.targets.get(self.target.selected() as usize)?;
        let label = self.label.text().trim().to_owned();
        let workspace = self.workspace.text().trim().to_owned();
        if label.is_empty() || workspace.is_empty() {
            return None;
        }
        Some(InstanceDraft {
            target_id: target.id.clone(),
            label,
            workspace,
            settings: self.models.selection(),
        })
    }

    fn submit(self: &Rc<Self>, app: &Rc<Desktop>) {
        if self.sending.get() || !app.on_deployment(&self.owner, &self.deployment) {
            return;
        }
        let mut pending = self.pending.borrow_mut();
        if pending.is_none() {
            if self.models.no_matches() {
                set_status(&self.status, "No model matches the filter.", true);
                return;
            }
            let Some(draft) = self.draft() else {
                set_status(
                    &self.status,
                    "Select a connection and enter a thread name and workspace.",
                    true,
                );
                return;
            };
            *pending = Some((Uuid::new_v4(), draft));
        }
        let (key, draft) = pending.as_ref().expect("saved instance request").clone();
        drop(pending);
        self.sending.set(true);
        self.fields.set_sensitive(false);
        self.create.set_sensitive(false);
        self.cancel.set_sensitive(false);
        self.dialog.set_deletable(false);
        set_status(&self.status, "Creating thread…", false);
        let client = self.owner.clone();
        let job = app
            .runtime
            .spawn(async move { draft.create::<Instance>(&client, key).await });
        let form = self.clone();
        let app = Rc::downgrade(app);
        gtk::glib::spawn_future_local(async move {
            let result = job
                .await
                .map_err(anyhow::Error::from)
                .and_then(|result| result);
            form.sending.set(false);
            form.create.set_sensitive(true);
            form.cancel.set_sensitive(true);
            form.dialog.set_deletable(true);
            match result {
                Ok(instance) => {
                    form.dialog.close();
                    if let Some(app) = app
                        .upgrade()
                        .filter(|app| app.on_deployment(&form.owner, &form.deployment))
                    {
                        app.inbox.ended.set(false);
                        app.open_instance(instance);
                        app.focus_editor();
                        app.refresh_fleet();
                    }
                }
                Err(error) => {
                    let rejected = error
                        .downcast_ref::<ApiFailure>()
                        .is_some_and(|e| (400..500).contains(&e.status));
                    if rejected {
                        form.pending.take();
                    }
                    form.fields.set_sensitive(rejected);
                    form.create.set_label(if rejected {
                        "Create"
                    } else {
                        "Recover creation"
                    });
                    set_status(&form.status, &format!("{error:#}"), true);
                }
            }
        });
    }
}

pub(super) fn dropdown(
    fields: &gtk::Box,
    label: &str,
    names: impl Iterator<Item = String>,
) -> gtk::DropDown {
    let names: Vec<_> = names.collect();
    let names: Vec<_> = names.iter().map(String::as_str).collect();
    let dropdown = gtk::DropDown::from_strings(&names);
    fields.append(&text(label));
    dropdown.update_property(&[gtk::accessible::Property::Label(label)]);
    fields.append(&dropdown);
    dropdown
}
