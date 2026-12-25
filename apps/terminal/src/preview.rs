use crate::{
    App, KeyCode,
    markdown::Accent,
    timeline::{Builder, Row, Tone},
};
use anyhow::Result;
use jet_client::coding::preview::{File, Kind};
use jet_terminal::{reader::Reader, text::inert};
use ratatui::layout::Rect;
use tokio::task::JoinHandle;

#[derive(Default)]
pub struct Preview {
    pub load: Option<JoinHandle<Result<File>>>,
    pub file: Option<File>,
    pub path: String,
    pub visible: bool,
    pub source: bool,
    pub area: Rect,
    pub reader: Reader,
    pub rows: Vec<Row>,
    pub error: Option<String>,
    width: usize,
}

impl Drop for Preview {
    fn drop(&mut self) {
        if let Some(load) = &self.load {
            load.abort();
        }
    }
}

impl App {
    pub fn show_answer(&mut self, answer: String) {
        self.composing = false;
        self.rail = None;
        self.preview = Preview::default();
        self.preview.visible = true;
        self.preview.finish(Ok(File::side_answer(answer)));
    }

    pub fn review_changes(&mut self) {
        let Some((client, id)) = self
            .client
            .clone()
            .zip(self.current().map(|i| i.id.clone()))
        else {
            return;
        };
        self.composing = false;
        self.rail = None;
        self.preview = Preview::default();
        self.preview.visible = true;
        self.preview.path = "Git changes".into();
        self.preview.load = Some(tokio::spawn(
            async move { File::changes(&client, &id).await },
        ));
    }

    pub fn open_preview(&mut self, path: String) {
        let Some((client, id)) = self
            .client
            .clone()
            .zip(self.current().map(|i| i.id.clone()))
        else {
            return;
        };
        self.composing = false;
        self.rail = None;
        self.preview = Preview::default();
        let preview = &mut self.preview;
        preview.visible = true;
        preview.path = path.clone();
        preview.load = Some(tokio::spawn(async move {
            File::load(&client, &id, &path).await
        }));
    }
}

impl Preview {
    pub fn finish(&mut self, result: Result<File>) {
        self.load = None;
        match result {
            Ok(file) => {
                self.path.clone_from(&file.path);
                self.source = file.kind == Kind::Code;
                self.file = Some(file);
            }
            Err(e) => self.error = Some(e.to_string()),
        }
    }

    pub fn toggle(&mut self) {
        if !self.path.is_empty() {
            self.visible = !self.visible;
        }
    }

    pub fn mode(&mut self) {
        if self
            .file
            .as_ref()
            .is_some_and(|file| file.kind != Kind::Code)
        {
            self.source = !self.source;
            self.width = 0;
            self.reader = Reader::default();
        }
    }

    pub fn key(&mut self, key: KeyCode) -> bool {
        let height = self.area.height.saturating_sub(2).max(1) as usize;
        match key {
            KeyCode::Esc | KeyCode::Char('f') => self.toggle(),
            KeyCode::Char('v') => self.mode(),
            KeyCode::Up | KeyCode::Char('k') => self.reader.scroll(-1, height),
            KeyCode::Down | KeyCode::Char('j') => self.reader.scroll(1, height),
            KeyCode::PageUp => self.reader.scroll(-(height as isize), height),
            KeyCode::PageDown => self.reader.scroll(height as isize, height),
            KeyCode::Home => self.reader.start(),
            KeyCode::End => self.reader.end(height),
            _ => return false,
        }
        true
    }

    pub fn layout(&mut self, width: usize) {
        let Some(file) = &self.file else { return };
        if width == self.width {
            return;
        }
        let mut output = Builder::default();
        if self.source {
            let mut parts = Vec::new();
            for (ink, token) in &file.tokens {
                for part in inert(token).split_inclusive('\n') {
                    let text = part.trim_end_matches('\n');
                    if !text.is_empty() {
                        parts.push((Some(Accent::Syntax(*ink)), text.into()));
                    }
                    if part.ends_with('\n') {
                        output.row_fragments(std::mem::take(&mut parts), Tone::Code, None);
                    }
                }
            }
            if !parts.is_empty() {
                output.row_fragments(parts, Tone::Code, None);
            }
        } else {
            self.reader.wrap_words();
            if let Some(reader) = &file.reader {
                output.reply(reader, width);
            } else {
                output.reply(&file.source(), width);
            }
        }
        self.reader.set(
            output.text.strip_suffix('\n').unwrap_or(&output.text),
            width,
        );
        self.rows = output.rows;
        self.width = width;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use jet_client::coding::highlight::Ink;

    #[test]
    fn side_answers_wrap_words_and_source_wraps_at_the_column() {
        let mut preview = Preview::default();
        preview.finish(Ok(File::side_answer("Open navigation.ts".into())));
        preview.layout(14);
        assert_eq!(preview.reader.visible(2).nth(1), Some("navigation.ts"));
        preview.mode();
        preview.layout(14);
        assert_eq!(preview.reader.visible(1).next(), Some("Open navigatio"));
    }

    #[test]
    fn render_scroll_and_collapse_keep_the_full_source() {
        let mut preview = Preview::default();
        preview.finish(Ok(File {
            path: "doc.html".into(),
            language: "HTML".into(),
            kind: Kind::Html,
            html: None,
            reader: Some("# Hello".into()),
            tokens: vec![(Some(Ink::Type), "<p>test</p>\n".repeat(12))],
        }));
        preview.toggle();
        preview.layout(40);
        assert_eq!(preview.reader.visible(1).next(), Some("Hello"));
        preview.key(KeyCode::Char('v'));
        preview.layout(40);
        assert_eq!(preview.rows.len(), 12);
        assert_eq!(
            preview.rows[1].accents[0].1,
            Accent::Syntax(Some(Ink::Type))
        );
        preview.key(KeyCode::End);
        let offset = preview.reader.anchor();
        assert!(offset > 0);
        preview.key(KeyCode::Esc);
        assert!(!preview.visible);
        preview.toggle();
        assert_eq!(preview.reader.anchor(), offset);
    }
}
