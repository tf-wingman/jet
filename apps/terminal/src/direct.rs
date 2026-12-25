use crate::{App, CommandResult, Direction, FormMode, Reply, Scope, ThreadCommand, WriteReply};
use anyhow::{Result, ensure};
use crossterm::event::{KeyCode, KeyEvent, KeyModifiers};
use jet_client::{
    api::{ApiFailure, ServiceClient},
    coding::{
        Attachment, ConnectionCatalog, InstanceDraft, ModelChoice, PendingInput, Selection,
        SettingsCommand, TurnReceipt, model_choices, models,
    },
};
use jet_terminal::{form::Form, text::TextInput, textarea::TextArea};
use tokio::time::Instant;
use uuid::Uuid;

pub struct Draft {
    pub text: TextArea,
    pub attachments: Vec<Attachment>,
    pub pending: Option<PendingInput>,
    command: Option<ThreadCommand>,
}

impl Default for Draft {
    fn default() -> Self {
        Self {
            text: TextArea::new(String::new()),
            attachments: vec![],
            pending: None,
            command: None,
        }
    }
}

pub fn rejection(error: &anyhow::Error) -> bool {
    error
        .downcast_ref::<ApiFailure>()
        .is_some_and(|e| (400..500).contains(&e.status) && e.status != 408 && !e.retryable)
}

pub async fn transmit(
    client: &ServiceClient,
    instance: &str,
    pending: &PendingInput,
    retry: bool,
) -> Result<TurnReceipt> {
    let receipt = if retry {
        match pending.receipt(client, instance).await {
            Err(error)
                if error
                    .downcast_ref::<ApiFailure>()
                    .is_some_and(|error| error.status == 404 && error.code == "unknown_turn") =>
            {
                pending.send(client, instance).await?
            }
            existing => existing?,
        }
    } else {
        pending.send(client, instance).await?
    };
    ensure!(
        receipt.instance_id == instance && receipt.request_id == pending.request_id.to_string(),
        "Jet returned another turn receipt"
    );
    Ok(receipt)
}

#[derive(Default)]
pub struct ModelPicker {
    options: Vec<ModelChoice>,
    model: usize,
    effort: usize,
    search: String,
}

impl ModelPicker {
    pub fn new(options: Vec<ModelChoice>, defaults: &Selection) -> Self {
        let model = options
            .iter()
            .position(|choice| choice.model == defaults.model)
            .unwrap_or(0);
        let effort = options
            .get(model)
            .map_or(0, |choice| choice.effort_index(&defaults.effort));
        Self {
            options,
            model,
            effort,
            search: String::new(),
        }
    }

    pub fn selection(&self) -> Option<Selection> {
        let option = self.options.get(self.model)?;
        Some(Selection {
            model: option.model.clone(),
            effort: option.efforts[self.effort].clone(),
        })
    }

    fn choose_model(&mut self, index: usize) {
        let preferred = self.selection().map_or(String::new(), |value| value.effort);
        self.model = index;
        self.effort = self.options[index].effort_index(&preferred);
    }

    fn matches(&self) -> Vec<usize> {
        self.options
            .iter()
            .enumerate()
            .filter_map(|(index, option)| {
                (option.model.to_lowercase().contains(&self.search)
                    || option.label.to_lowercase().contains(&self.search))
                .then_some(index)
            })
            .collect()
    }

    pub fn cycle(&mut self, model: bool, delta: isize) {
        if model {
            let offered = self.matches();
            if offered.is_empty() {
                return;
            }
            let index = offered
                .iter()
                .position(|index| *index == self.model)
                .unwrap_or(0);
            self.choose_model(offered[wrap(index, delta, offered.len())]);
        } else if let Some(active) = self.options.get(self.model) {
            self.effort = wrap(self.effort, delta, active.efforts.len());
        }
    }

    pub fn filter(&mut self, input: Option<char>) {
        if let Some(input) = input {
            self.search.extend(input.to_lowercase());
        } else {
            self.search.pop();
        }
        let offered = self.matches();
        if !offered.contains(&self.model)
            && let Some(index) = offered.first()
        {
            self.choose_model(*index);
        }
    }

    pub fn update(&self, form: &mut Form, offset: usize) {
        let selection = self.selection();
        let model = self
            .options
            .get(self.model)
            .map_or_else(|| "Tool default".to_owned(), |value| value.label.clone());
        let model = if self.search.is_empty() {
            model
        } else {
            let matches = self.matches();
            let selected = matches.iter().position(|index| *index == self.model);
            match selected {
                Some(index) => format!(
                    "{model}  [{} · {}/{}]",
                    self.search,
                    index + 1,
                    matches.len()
                ),
                None => format!("{model}  [{} · No matches]", self.search),
            }
        };
        form.fields[offset].1 = TextInput::new(model);
        form.fields[offset + 1].1 =
            TextInput::new(selection.map_or_else(|| "Tool default".into(), |value| value.effort));
    }
}

fn wrap(index: usize, delta: isize, count: usize) -> usize {
    (index as isize + delta).rem_euclid(count as isize) as usize
}

pub fn picker_key(picker: &mut ModelPicker, form: &mut Form, offset: usize, key: KeyEvent) -> bool {
    let model = form.focus == offset;
    match key.code {
        KeyCode::Left | KeyCode::Up => picker.cycle(model, -1),
        KeyCode::Right | KeyCode::Down => picker.cycle(model, 1),
        KeyCode::Char(' ') if !model => picker.cycle(model, 1),
        KeyCode::Char(character)
            if model
                && !key
                    .modifiers
                    .intersects(KeyModifiers::CONTROL | KeyModifiers::ALT) =>
        {
            picker.filter(Some(character))
        }
        KeyCode::Backspace if model => picker.filter(None),
        _ => return false,
    }
    picker.update(form, offset);
    true
}

pub struct SettingsEditor {
    instance: String,
    tool_name: String,
    etag: String,
    initial: Selection,
    pub picker: ModelPicker,
    pub pending: Option<SettingsCommand>,
}

impl SettingsEditor {
    async fn load(client: &ServiceClient, id: &str) -> Result<Self> {
        let version = client
            .read::<crate::Instance>(&format!("instances/{id}"))
            .await?;
        let instance = version.data;
        ensure!(instance.id == id, "Jet returned a different thread");
        let etag = version
            .etag
            .ok_or_else(|| anyhow::anyhow!("Jet did not return the thread version"))?;
        let available = models(client, &instance.target.id).await?;
        let initial = Selection {
            model: instance.model,
            effort: instance.effort,
        };
        let picker = ModelPicker::new(model_choices(available, &initial), &initial);
        Ok(Self {
            instance: instance.id,
            tool_name: instance.tool_name,
            etag,
            initial,
            picker,
            pending: None,
        })
    }

    pub fn form(&self) -> Form {
        let mut form = Form::new(
            &format!("{} model settings", self.tool_name),
            [
                ("Model · ← / → or type to find".into(), String::new()),
                ("Reasoning · ← / →".into(), String::new()),
            ],
            "Save settings",
        );
        self.picker.update(&mut form, 0);
        form
    }

    pub fn command(&mut self) -> Option<SettingsCommand> {
        if self.pending.is_none() {
            let selection = self
                .picker
                .selection()
                .filter(|value| *value != self.initial)?;
            self.pending = Some(SettingsCommand::new(
                self.instance.clone(),
                self.etag.clone(),
                selection,
            ));
        }
        self.pending.clone()
    }
}

pub struct Creation {
    catalog: ConnectionCatalog,
    selected: usize,
    pub model: ModelPicker,
    pub pending: Option<(Uuid, InstanceDraft)>,
}

impl Creation {
    pub async fn load(client: &ServiceClient, target: Option<&str>) -> Result<Option<Self>> {
        let catalog = ConnectionCatalog::load(client).await?;
        if catalog.targets.is_empty() {
            return Ok(None);
        }
        let selected = catalog
            .targets
            .iter()
            .position(|option| Some(option.id.as_str()) == target)
            .unwrap_or(0);
        let mut creation = Self {
            catalog,
            selected,
            model: ModelPicker::default(),
            pending: None,
        };
        creation.reset_model();
        Ok(Some(creation))
    }

    fn reset_model(&mut self) {
        let target = &self.catalog.targets[self.selected];
        self.model = ModelPicker::new(target.models.clone(), &Selection::default());
    }

    pub fn form(&self) -> Form {
        let mut form = Form::new(
            "New thread",
            [
                ("Thread name".into(), String::new()),
                ("Project directory".into(), String::new()),
                ("Destination · ← / →".into(), String::new()),
                ("Model · ← / → or type to find".into(), String::new()),
                ("Reasoning · ← / →".into(), String::new()),
            ],
            "Create thread",
        );
        self.update(&mut form);
        form
    }

    fn update(&self, form: &mut Form) {
        form.fields[2].1 = TextInput::new(self.catalog.targets[self.selected].name());
        self.model.update(form, 3);
    }

    pub fn cycle(&mut self, form: &mut Form, delta: isize) {
        if form.focus >= 3 {
            self.model.cycle(form.focus == 3, delta);
        } else {
            self.selected = wrap(self.selected, delta, self.catalog.targets.len());
            self.reset_model();
        }
        self.update(form);
    }

    pub fn draft(&self, form: &Form) -> Result<InstanceDraft> {
        let label = form.fields[0].1.text().trim();
        let workspace = form.fields[1].1.text().trim();
        ensure!(
            !label.is_empty() && !workspace.is_empty(),
            "Enter a label and workspace"
        );
        let settings = self.model.selection();
        Ok(InstanceDraft {
            target_id: self.catalog.targets[self.selected].id.clone(),
            label: label.into(),
            workspace: workspace.into(),
            settings,
        })
    }
}

impl App {
    pub(super) fn model_settings_available(&self) -> bool {
        self.can_send()
            && !self.active_turn()
            && self.draft().is_none_or(|draft| draft.pending.is_none())
    }

    pub(super) fn model_settings_form(&mut self) {
        if self.write.is_some() || !self.model_settings_available() {
            return;
        }
        let Some(client) = self.client.clone() else {
            return;
        };
        let Some(id) = self.current().map(|instance| instance.id.clone()) else {
            return;
        };
        self.stop_read();
        self.error = None;
        self.job = Some(tokio::spawn(async move {
            Ok(Reply::Settings(Box::new(
                SettingsEditor::load(&client, &id).await?,
            )))
        }));
    }

    pub(super) fn scope(&self) -> Option<Scope> {
        let instance = self.current()?;
        Some((self.endpoint_identity.clone(), instance.id.clone()))
    }

    pub(super) fn can_send(&self) -> bool {
        self.has_action("send")
    }

    pub(super) fn has_action(&self, action: &str) -> bool {
        self.coding
            .as_ref()
            .is_some_and(|state| state.actions.iter().any(|a| a == action))
    }

    pub(super) fn draft(&self) -> Option<&Draft> {
        self.drafts.get(&self.scope()?)
    }

    pub(super) fn draft_mut(&mut self) -> Option<&mut Draft> {
        let scope = self.scope()?;
        Some(self.drafts.entry(scope).or_default())
    }

    pub(super) fn clear_thread(&mut self) {
        self.reading = false;
        self.inspected = None;
        self.coding = None;
        self.live.close();
        self.timeline = Default::default();
        self.preview = Default::default();
        self.live_dialog = None;
        self.control_status = None;
        self.poll_at = None;
        self.composing = false;
        self.details = false;
    }

    pub(super) fn poll_thread(&mut self) {
        self.poll_at = None;
        let Some((client, instance)) = self.client.clone().zip(self.current()) else {
            return;
        };
        let id = instance.id.clone();
        self.job = Some(tokio::spawn(async move {
            let state = client.get(&format!("instances/{id}/coding")).await?;
            Ok(Reply::Coding(state))
        }));
    }

    pub(super) fn create_form(&mut self) {
        if !self.coding_enabled || self.write.is_some() {
            return;
        }
        let Some(client) = self.client.clone() else {
            return;
        };
        let target = if self.rail.is_some() || !self.reading {
            self.selection
                .selected()
                .and_then(|index| self.fleet.as_ref()?.rows.get(index))
                .map(|row| row.target().to_owned())
        } else {
            self.current().map(|item| item.target.id.clone())
        };
        self.stop_read();
        self.error = None;
        self.job = Some(tokio::spawn(async move {
            Ok(Reply::Catalog(
                Creation::load(&client, target.as_deref())
                    .await?
                    .map(Box::new),
            ))
        }));
    }

    pub(super) fn can_edit_draft(&self) -> bool {
        if self.write.is_some() && self.draft().is_some_and(|draft| draft.command.is_some()) {
            return false;
        }
        if self
            .current()
            .is_none_or(|instance| instance.status == "ended")
        {
            return false;
        }
        self.coding_enabled || self.draft().is_some()
    }

    pub(super) fn compose(&mut self) {
        if self.can_edit_draft() && self.draft().is_none_or(|draft| draft.pending.is_none()) {
            self.draft_mut();
            self.composing = true;
        }
    }

    pub(super) fn insert_command(&mut self, name: &str) {
        let Some(draft) = self.draft_mut() else {
            return;
        };
        if draft.pending.is_some() || !name.starts_with(draft.text.text()) {
            self.error = Some("Finish your current draft before starting a command.".into());
            return;
        }
        draft.text = TextArea::new(format!("{name} "));
        self.error = None;
        self.rail = None;
        self.compose();
    }

    pub(super) fn send(&mut self) {
        if !self.reading || self.write.is_some() {
            return;
        }
        let Some((client, scope)) = self.client.clone().zip(self.scope()) else {
            return;
        };
        if let Some(draft) = self.draft()
            && draft.pending.is_none()
        {
            let input = draft.text.text();
            let command = ThreadCommand::parse(input, !draft.attachments.is_empty());
            match command {
                Err(error) => {
                    self.error = Some(error.to_string());
                    return;
                }
                Ok(Some(command)) => {
                    if command.name == "compact" && self.active_turn() {
                        self.error = Some("Wait for this turn to finish before compacting.".into());
                        return;
                    }
                    // Reuse a receipt key when a reply was lost.
                    let command = draft
                        .command
                        .as_ref()
                        .filter(|prior| prior.name == command.name && prior.text == command.text)
                        .cloned()
                        .unwrap_or(command);
                    self.drafts.entry(scope.clone()).or_default().command = Some(command.clone());
                    self.composing = false;
                    self.error = None;
                    self.write = Some(tokio::spawn(async move {
                        let result = command.run(&scope.1).await;
                        WriteReply::Command(scope, result)
                    }));
                    return;
                }
                Ok(None) if input == "/" => return,
                Ok(None) => {}
            }
        }
        let can_send = self.can_send();
        if !can_send && self.draft().is_none_or(|draft| draft.pending.is_none()) {
            return;
        }
        let Some(draft) = self.draft_mut() else {
            return;
        };
        let retry = draft.pending.is_some();
        if !retry {
            if draft.text.text().trim().is_empty() && draft.attachments.is_empty() {
                return;
            }
            draft.pending = Some(PendingInput::new(
                draft.text.text().to_owned(),
                draft.attachments.clone(),
            ));
        }
        let pending = draft.pending.clone().expect("pending turn");
        self.composing = false;
        self.error = None;
        self.write = Some(tokio::spawn(async move {
            let result = transmit(&client, &scope.1, &pending, retry).await;
            WriteReply::Sent(scope, result)
        }));
    }

    pub(super) fn attach(&mut self) {
        if !self.reading
            || self.write.is_some()
            || !self.can_send()
            || self.draft().is_some_and(|draft| draft.pending.is_some())
        {
            return;
        }
        self.form_mode = FormMode::Attachment;
        self.form = Some(Form::new(
            "Attach a local file",
            [("Path".into(), String::new())],
            "Upload",
        ));
    }

    pub(super) fn write_reply(&mut self, reply: WriteReply) {
        match reply {
            WriteReply::Settings(Ok(instance)) => {
                if self
                    .current()
                    .is_some_and(|current| current.id == instance.id)
                {
                    self.inspected = Some(instance);
                }
                self.model_settings = None;
                self.form = None;
                self.compose();
            }
            WriteReply::Settings(Err(error)) => {
                if rejection(&error) {
                    self.form = None;
                    self.model_settings = None;
                }
                self.error = Some(error.to_string());
            }
            WriteReply::Live(scope, result) => self.live_reply(scope, result),
            WriteReply::Command(scope, result) => {
                let current = self.reading && self.scope().as_ref() == Some(&scope);
                if let Some(draft) = self.drafts.get_mut(&scope) {
                    if result.is_ok() {
                        draft.text = TextArea::new(String::new());
                    }
                    if result.is_ok() || result.as_ref().is_err_and(rejection) {
                        draft.command = None;
                    }
                }
                if !current {
                    return;
                }
                match result {
                    Ok(CommandResult::Side { answer }) => self.show_answer(answer),
                    Ok(CommandResult::Fork { instance }) => {
                        self.open_thread(*instance);
                        self.refresh_at = Instant::now();
                    }
                    Ok(CommandResult::Notice { message }) => {
                        self.control_status = Some(message);
                        self.load_transcript(Direction::First);
                        self.compose();
                    }
                    Err(error) => {
                        self.error = Some(error.to_string());
                        self.compose();
                    }
                }
            }
            WriteReply::Sent(scope, Ok(receipt)) => {
                self.drafts.remove(&scope);
                if self.reading && self.scope().as_ref() == Some(&scope) {
                    if !self.live.connected {
                        if let Some(state) = &mut self.coding {
                            state.actions.clear();
                            state.turn = Some(receipt);
                        }
                        self.poll_at = Some(Instant::now());
                    }
                    self.load_transcript(Direction::First);
                    if self.rail.is_none() && self.form.is_none() && self.live_dialog.is_none() {
                        self.compose();
                    }
                }
            }
            WriteReply::Sent(scope, Err(error)) => {
                let rejected = rejection(&error);
                if rejected && let Some(draft) = self.drafts.get_mut(&scope) {
                    draft.pending = None;
                }
                if self.reading && self.scope().as_ref() == Some(&scope) {
                    self.error = Some(if rejected {
                        error.to_string()
                    } else {
                        format!("Send outcome unknown · Ctrl-S recover · {error}")
                    });
                    self.poll_at = Some(Instant::now());
                }
            }
            WriteReply::Attached(scope, result) => match result {
                Ok(file) => self.drafts.entry(scope).or_default().attachments.push(file),
                Err(error) => self.error = Some(error.to_string()),
            },
            WriteReply::HostAdded(Ok(host)) => {
                self.error = None;
                self.form = None;
                self.history = false;
                if self.reading && self.rail.is_none() {
                    self.toggle_threads();
                }
                self.load_hosts(Some(host.id));
            }
            WriteReply::HostAdded(Err(error)) => self.error = Some(error.to_string()),
            WriteReply::Created(Ok(instance)) => {
                self.creation = None;
                self.form = None;
                self.history = false;
                self.open_thread(instance);
                self.compose();
            }
            WriteReply::Created(Err(error)) => {
                if rejection(&error)
                    && let Some(creation) = &mut self.creation
                {
                    creation.pending = None;
                }
                self.error = Some(error.to_string());
            }
        }
    }
}
