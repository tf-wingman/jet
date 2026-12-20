//! Current-state stream and turn requests for the selected Conversation.

use crate::{App, Scope, WriteReply, direct::rejection};
use anyhow::{Result, ensure};
use crossterm::event::{KeyCode, KeyEvent};
use jet_client::{
    api::ServiceClient,
    coding::{CodingSnapshot, Decision, answer, events, work::WorkSummary},
};
use jet_terminal::{
    form::{Form, FormAction},
    reader::Reader,
};
use std::time::Duration;
use tokio::{sync::watch, task::JoinHandle, time::Instant};
use uuid::Uuid;

#[derive(Clone)]
pub enum Update {
    Snapshot(Box<CodingSnapshot>),
    Disconnected(String),
}

#[derive(Default)]
pub struct Live {
    task: Option<JoinHandle<()>>,
    pub updates: Option<watch::Receiver<Option<Update>>>,
    pub connected: bool,
    pub unavailable: Option<String>,
    pub text: String,
    pub work: Option<WorkSummary>,
    pub refresh_history: bool,
}

impl Live {
    pub fn open(&mut self, client: ServiceClient, instance: String) {
        self.close();
        let (sender, receiver) = watch::channel(None);
        self.updates = Some(receiver);
        self.task = Some(tokio::spawn(async move {
            let mut delay = 1;
            loop {
                let quit = sender.closed();
                let mut connected = false;
                let result = tokio::select! {
                    result = events(&client, &instance, |snapshot| {
                        connected = true;
                        let _ = sender.send(Some(Update::Snapshot(Box::new(snapshot))));
                    }) => result,
                    _ = quit => break,
                };
                if connected {
                    delay = 1;
                }
                if let Err(error) = result
                    && sender
                        .send(Some(Update::Disconnected(error.to_string())))
                        .is_err()
                {
                    break;
                }
                tokio::select! {
                    _ = tokio::time::sleep(Duration::from_secs(delay)) => {}
                    _ = sender.closed() => break,
                }
                delay = (delay * 2).min(20);
            }
        }));
    }

    pub fn close(&mut self) {
        if let Some(task) = self.task.take() {
            task.abort();
        }
        *self = Self::default();
    }
}

#[derive(Clone)]
pub struct Pending {
    scope: Scope,
    key: Uuid,
    request: Decision,
    choice: String,
}

pub type Receipt = Box<Decision>;

impl Pending {
    async fn execute(&self, client: &ServiceClient) -> Result<Receipt> {
        let receipt = answer(client, &self.scope.1, &self.request, self.key, &self.choice).await?;
        ensure!(
            receipt.id == self.request.id
                && receipt.request_id == self.request.request_id
                && receipt.closed,
            "Jet returned a different decision"
        );
        Ok(Box::new(receipt))
    }
}

pub struct Dialog {
    scope: Scope,
    requests: Vec<Decision>,
    selected: usize,
    choice: usize,
    allow_answer: bool,
    pub form: Form,
    pub details: Reader,
}

impl Dialog {
    fn decisions(scope: Scope, requests: Vec<Decision>, allow_answer: bool) -> Self {
        let initial = requests
            .iter()
            .position(|request| !request.closed)
            .unwrap_or(0);
        let mut dialog = Self {
            scope,
            requests,
            selected: initial,
            choice: 0,
            allow_answer,
            form: Form::new("Turn requests", [], "Answer"),
            details: Reader::default(),
        };
        dialog.refresh();
        dialog
    }

    fn refresh(&mut self) {
        let decision = &self.requests[self.selected];
        let mut fields = vec![(
            format!(
                "Request {} of {} · ← / →",
                self.selected + 1,
                self.requests.len()
            ),
            decision.prompt.title.clone(),
        )];
        let mut details = decision.prompt.detail.clone();
        let available = !decision.closed && self.allow_answer;
        if decision.closed {
            details.push_str(&format!(
                "\nClosed · {}",
                decision.choice.as_deref().unwrap_or("No answer")
            ));
        } else if available {
            let selected_choice = decision.prompt.choices.get(self.choice);
            if !decision.prompt.choices.is_empty() {
                fields.push((
                    "Answer choice · ← / →".into(),
                    selected_choice
                        .map_or("Type an answer", |item| item.label.as_str())
                        .into(),
                ));
            }
            if selected_choice.is_none() && decision.prompt.allow_text {
                fields.push(("Answer".into(), String::new()));
            }
        } else {
            details.push_str("\nAnswer unavailable");
        }
        let focus = self.form.focus;
        self.form = Form::new(
            "Turn requests",
            fields,
            if available { "Answer" } else { "Close" },
        );
        self.form.focus = focus.min(self.form.fields.len());
        self.details.set(&details, 80);
    }

    fn selector(&self, index: usize) -> bool {
        let request = &self.requests[self.selected];
        index == 0
            || (index == 1
                && self.allow_answer
                && !request.closed
                && !request.prompt.choices.is_empty())
    }

    fn cycle(&mut self, delta: isize) {
        if self.form.focus == 0 {
            self.selected =
                (self.selected as isize + delta).rem_euclid(self.requests.len() as isize) as usize;
            self.choice = 0;
        } else {
            let prompt = &self.requests[self.selected].prompt;
            let count = prompt.choices.len() + usize::from(prompt.allow_text);
            if count != 0 {
                self.choice = (self.choice as isize + delta).rem_euclid(count as isize) as usize;
            }
        }
        self.refresh();
    }

    pub fn key(&mut self, key: KeyEvent) -> Option<FormAction> {
        match key.code {
            KeyCode::PageUp => self.details.scroll(-3, 3),
            KeyCode::PageDown => self.details.scroll(3, 3),
            KeyCode::Left | KeyCode::Up if self.selector(self.form.focus) => self.cycle(-1),
            KeyCode::Right | KeyCode::Down if self.selector(self.form.focus) => self.cycle(1),
            KeyCode::Tab | KeyCode::BackTab | KeyCode::Enter | KeyCode::Esc => {
                return self.form.key(key);
            }
            _ if !self.selector(self.form.focus) => return self.form.key(key),
            _ => {}
        }
        None
    }

    pub fn paste(&mut self, text: &str) {
        if !self.selector(self.form.focus) {
            self.form.paste(text);
        }
    }

    fn command(&self) -> Result<Option<Pending>> {
        let request = &self.requests[self.selected];
        if !self.allow_answer || request.closed {
            return Ok(None);
        }
        let choice = if let Some(item) = request.prompt.choices.get(self.choice) {
            item.id.clone()
        } else {
            let text = self.form.fields.last().map_or("", |field| field.1.text());
            ensure!(
                request.prompt.allow_text && !text.trim().is_empty(),
                "Enter an answer"
            );
            text.to_owned()
        };
        Ok(Some(Pending {
            scope: self.scope.clone(),
            key: Uuid::new_v4(),
            request: request.clone(),
            choice,
        }))
    }
}

impl App {
    pub(super) fn decisions_dialog(&mut self, expected: Option<&str>) {
        let Some(scope) = self.scope() else { return };
        if self.write.is_some() || self.pending_control.contains_key(&scope) {
            return;
        }
        if let Some(state) = &self.coding
            && !state.requests.is_empty()
            && expected.is_none_or(|expected| {
                state
                    .turn
                    .as_ref()
                    .is_some_and(|turn| turn.request_id == expected)
            })
        {
            self.composing = false;
            self.live_dialog = Some(Dialog::decisions(
                scope,
                state.requests.clone(),
                self.has_action("answer"),
            ));
        }
    }

    pub(super) fn live_form_action(&mut self, action: FormAction, column: usize, width: usize) {
        let Some(dialog) = &mut self.live_dialog else {
            return;
        };
        match action {
            FormAction::Focus(index) => {
                if dialog.selector(index) {
                    dialog.form.focus = index;
                    dialog.cycle(1);
                } else {
                    dialog.form.click(index, column, width);
                }
            }
            FormAction::Cancel => self.live_dialog = None,
            FormAction::Submit => match dialog.command() {
                Ok(command) => {
                    self.live_dialog = None;
                    if let Some(command) = command
                        && self.scope().as_ref() == Some(&command.scope)
                    {
                        self.pending_control.insert(command.scope.clone(), command);
                        self.retry_control();
                    }
                }
                Err(error) => self.error = Some(error.to_string()),
            },
        }
    }

    pub(super) fn retry_control(&mut self) {
        if !self.reading || self.write.is_some() {
            return;
        }
        let Some((client, scope)) = self.client.clone().zip(self.scope()) else {
            return;
        };
        let Some(command) = self.pending_control.get(&scope).cloned() else {
            return;
        };
        self.control_status = None;
        self.error = None;
        self.write = Some(tokio::spawn(async move {
            WriteReply::Live(scope, command.execute(&client).await)
        }));
    }

    pub(super) fn live_reply(&mut self, scope: Scope, result: Result<Receipt>) {
        if result.as_ref().err().is_none_or(rejection) {
            self.pending_control.remove(&scope);
        }
        if !self.reading || self.scope().as_ref() != Some(&scope) {
            return;
        }
        match result {
            Ok(answer) => {
                self.control_status = Some(format!(
                    "Request closed · {}",
                    answer.choice.as_deref().unwrap_or("No answer")
                ));
                if let Some(state) = &mut self.coding
                    && let Some(decision) = state
                        .requests
                        .iter_mut()
                        .find(|decision| decision.id == answer.id)
                {
                    *decision = *answer;
                }
                self.live.refresh_history = true;
            }
            Err(error) => {
                self.error = Some(if rejection(&error) {
                    error.to_string()
                } else {
                    format!("Answer response unavailable · u Retry · {error}")
                });
            }
        }
        if !self.live.connected {
            self.poll_at = Some(Instant::now());
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use jet_client::coding::{Choice, DecisionPrompt};

    #[test]
    fn a_decision_selection_binds_the_offered_choice_to_its_original_turn() {
        let decision = Decision {
            id: "approval-1".into(),
            request_id: "turn-1".into(),
            question_entry_id: "question-1".into(),
            prompt: DecisionPrompt {
                title: "Write access".into(),
                detail: "Edit the workspace".into(),
                choices: vec![
                    Choice {
                        id: "grant".into(),
                        label: "Grant write".into(),
                    },
                    Choice {
                        id: "deny".into(),
                        label: "Deny write".into(),
                    },
                ],
                allow_text: false,
            },
            choice: None,
            answer_entry_id: None,
            closed: false,
        };
        let scope = ("jet-service".into(), "instance-1".into());
        let mut dialog = Dialog::decisions(scope.clone(), vec![decision], true);
        dialog.form.focus = 1;
        dialog.cycle(1);
        let pending = dialog.command().unwrap().unwrap();
        assert_eq!(pending.scope, scope);
        assert_eq!(pending.request.request_id, "turn-1");
        assert_eq!(pending.request.id, "approval-1");
        assert_eq!(pending.choice, "deny");
    }
}
