use super::{preview, work::WorkSummary};
use pulldown_cmark::{Event, Options, Parser, Tag, TagEnd};
use serde::Deserialize;
use std::fmt::Write as _;

#[derive(Deserialize)]
pub struct Transcript {
    pub context: Option<super::commands::ContextUsage>,
    pub items: Vec<Entry>,
    pub previous_cursor: Option<String>,
    pub next_cursor: Option<String>,
}

#[derive(Deserialize)]
pub struct Entry {
    pub id: Option<String>,
    pub sequence: u64,
    pub kind: String,
    pub at: String,
    pub text: String,
    pub work: Option<WorkSummary>,
}

impl Transcript {
    pub fn contains(&self, id: &str) -> bool {
        self.items
            .iter()
            .any(|entry| entry.id.as_deref() == Some(id))
    }

    pub fn rows(&self) -> impl Iterator<Item = &[Entry]> {
        self.items
            .chunk_by(|left, right| left.activity() && right.activity())
    }
}

impl Entry {
    pub fn prompt(&self) -> bool {
        self.kind == "input"
    }

    pub fn reply(&self) -> bool {
        matches!(self.kind.as_str(), "result" | "output")
    }

    pub fn activity(&self) -> bool {
        !(self.work.is_some()
            || self.prompt()
            || self.reply()
            || matches!(self.kind.as_str(), "error" | "safety_error" | "timeout"))
    }

    pub fn content(&self) -> &str {
        &self.text
    }
}

/// Plain text for terminals or escaped Pango markup for GTK labels.
pub fn format_reply(markdown: &str, styled: bool) -> String {
    format_markdown(markdown, styled, &[])
}

pub fn format_reply_with_paths(markdown: &str, paths: &[String]) -> String {
    format_markdown(markdown, true, paths)
}

/// Graphical reply blocks. Table cells carry the same escaped inline markup as prose.
pub enum ReplyBlock {
    Text(String),
    Code { language: String, source: String },
    Table(Vec<Vec<String>>),
}

pub fn reply_blocks(markdown: &str, paths: &[String]) -> Vec<ReplyBlock> {
    let parser = Parser::new_ext(markdown, MARKDOWN_OPTIONS | Options::ENABLE_TABLES);
    let mut events = parser.peekable();
    let mut blocks = Vec::new();
    let mut lists = Vec::new();
    while events.peek().is_some() {
        if let Some(Event::Start(Tag::CodeBlock(kind))) =
            events.next_if(|event| matches!(event, Event::Start(Tag::CodeBlock(_))))
        {
            let mut source = String::new();
            for event in events.by_ref() {
                match event {
                    Event::Text(text) => source.push_str(&text),
                    Event::End(TagEnd::CodeBlock) => break,
                    _ => {}
                }
            }
            blocks.push(ReplyBlock::Code {
                language: super::highlight::language(kind),
                source,
            });
            continue;
        }
        if events
            .next_if(|e| matches!(e, Event::Start(Tag::Table(_))))
            .is_none()
        {
            let mut prose = Vec::new();
            while let Some(event) =
                events.next_if(|e| !matches!(e, Event::Start(Tag::Table(_) | Tag::CodeBlock(_))))
            {
                prose.push(event);
            }
            let text = format_events(prose, true, paths, &mut lists);
            if !text.is_empty() {
                blocks.push(ReplyBlock::Text(text));
            }
            continue;
        }

        let mut rows = Vec::new();
        let mut row = Vec::new();
        while let Some(event) = events.next() {
            match event {
                Event::Start(Tag::TableCell) => {
                    let content = events
                        .by_ref()
                        .take_while(|e| !matches!(e, Event::End(TagEnd::TableCell)));
                    row.push(format_events(content, true, paths, &mut Vec::new()));
                }
                Event::End(TagEnd::TableHead | TagEnd::TableRow) => {
                    rows.push(std::mem::take(&mut row))
                }
                Event::End(TagEnd::Table) => break,
                _ => {}
            }
        }
        blocks.push(ReplyBlock::Table(rows));
    }
    blocks
}

const MARKDOWN_OPTIONS: Options = Options::ENABLE_STRIKETHROUGH.union(Options::ENABLE_TASKLISTS);

fn format_markdown(markdown: &str, styled: bool, paths: &[String]) -> String {
    format_events(
        Parser::new_ext(markdown, MARKDOWN_OPTIONS),
        styled,
        paths,
        &mut Vec::new(),
    )
}

fn format_events<'a>(
    events: impl IntoIterator<Item = Event<'a>>,
    styled: bool,
    paths: &[String],
    lists: &mut Vec<Option<u64>>,
) -> String {
    let mut formatted = String::new();
    let mut links = Vec::new();
    let mut in_block = false;
    for event in events {
        match event {
            Event::Start(Tag::Heading { .. }) if styled => formatted.push_str("<big><b>"),
            Event::Start(Tag::Strong) if styled => formatted.push_str("<b>"),
            Event::End(TagEnd::Heading(_) | TagEnd::Strong) if styled => {
                formatted.push_str("</b>");
                if matches!(event, Event::End(TagEnd::Heading(_))) {
                    formatted.push_str("</big>");
                    break_lines(&mut formatted, 2);
                }
            }
            Event::Start(Tag::Emphasis) if styled => formatted.push_str("<i>"),
            Event::End(TagEnd::Emphasis) if styled => formatted.push_str("</i>"),
            Event::Start(Tag::Strikethrough) if styled => formatted.push_str("<s>"),
            Event::End(TagEnd::Strikethrough) if styled => formatted.push_str("</s>"),
            Event::Start(Tag::CodeBlock(_)) => {
                in_block = true;
                break_lines(&mut formatted, 1);
                if styled {
                    formatted.push_str("<tt>");
                }
            }
            Event::End(TagEnd::CodeBlock) => {
                in_block = false;
                if styled {
                    formatted.push_str("</tt>");
                }
                break_lines(&mut formatted, 2);
            }
            Event::Text(text) if styled && links.is_empty() && !in_block => {
                let mut rest = text.as_ref();
                for path in preview::mentions(&text) {
                    if let Some((prefix, tail)) = rest.split_once(path) {
                        literal(&mut formatted, prefix, true);
                        let _ = write!(formatted, "<a href=\"{}\">", preview::file_uri(path));
                        literal(&mut formatted, path, true);
                        formatted.push_str("</a>");
                        rest = tail;
                    }
                }
                literal(&mut formatted, rest, true);
            }
            Event::Text(text) | Event::Html(text) | Event::InlineHtml(text) => {
                literal(&mut formatted, &text, styled);
            }
            Event::Code(code) => {
                let file = if styled && links.is_empty() {
                    preview::inline(&code, paths)
                } else {
                    None
                };
                if let Some(path) = &file {
                    let _ = write!(formatted, "<a href=\"{}\">", preview::file_uri(path));
                }
                if styled {
                    formatted.push_str("<tt>");
                }
                literal(&mut formatted, &code, styled);
                if styled {
                    formatted.push_str("</tt>");
                }
                if file.is_some() {
                    formatted.push_str("</a>");
                }
            }
            Event::Start(Tag::List(start)) => lists.push(start),
            Event::Start(Tag::Item) => {
                break_lines(&mut formatted, 1);
                formatted.push_str(&"  ".repeat(lists.len().saturating_sub(1)));
                if let Some(Some(number)) = lists.last_mut() {
                    let _ = write!(formatted, "{number}. ");
                    *number = number.saturating_add(1);
                } else {
                    formatted.push_str("• ");
                }
            }
            Event::End(TagEnd::List(_)) => {
                lists.pop();
                break_lines(&mut formatted, if lists.is_empty() { 2 } else { 1 });
            }
            Event::Start(Tag::Link { dest_url, .. }) => {
                let file = styled.then(|| preview::link(&dest_url)).flatten();
                if let Some(path) = &file {
                    let _ = write!(formatted, "<a href=\"{}\">", preview::file_uri(path));
                } else if styled {
                    formatted.push_str("<u>");
                }
                links.push((dest_url, file.is_some()));
            }
            Event::End(TagEnd::Link) => {
                if let Some((url, file)) = links.pop() {
                    if file {
                        formatted.push_str("</a>");
                    } else {
                        if styled {
                            formatted.push_str("</u>");
                        }
                        formatted.push_str(" (");
                        literal(&mut formatted, &url, styled);
                        formatted.push(')');
                    }
                }
            }
            Event::Start(Tag::BlockQuote(_)) => {
                break_lines(&mut formatted, 1);
                formatted.push_str("│ ");
            }
            Event::End(TagEnd::Paragraph | TagEnd::Heading(_) | TagEnd::BlockQuote(_)) => {
                break_lines(&mut formatted, 2);
            }
            Event::TaskListMarker(checked) => {
                formatted.push_str(if checked { "☑ " } else { "☐ " })
            }
            Event::SoftBreak => formatted.push(' '),
            Event::HardBreak => formatted.push('\n'),
            Event::Rule => {
                break_lines(&mut formatted, 1);
                formatted.push_str("────");
                break_lines(&mut formatted, 2);
            }
            _ => {}
        }
    }
    formatted.trim_end_matches('\n').to_owned()
}

fn break_lines(output: &mut String, count: usize) {
    if !output.is_empty() {
        let current = output
            .bytes()
            .rev()
            .take_while(|byte| *byte == b'\n')
            .count();
        output.extend(std::iter::repeat_n('\n', count.saturating_sub(current)));
    }
}

fn literal(output: &mut String, text: &str, styled: bool) {
    if !styled {
        output.push_str(text);
        return;
    }
    for character in text.chars() {
        match character {
            '&' => output.push_str("&amp;"),
            '<' => output.push_str("&lt;"),
            '>' => output.push_str("&gt;"),
            _ => output.push(character),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fences_keep_source_and_surrounding_list_numbers() {
        let blocks = reply_blocks(
            "1. Before\n\n   ~~~js filename\n   x < 1\n   ~~~\n\n2. After",
            &[],
        );
        let [
            ReplyBlock::Text(_),
            ReplyBlock::Code { language, source },
            ReplyBlock::Text(last),
        ] = blocks.as_slice()
        else {
            panic!("missing code")
        };
        assert_eq!(language, "js");
        assert_eq!(source, "x < 1\n");
        assert!(last.starts_with("2. After"));
    }

    #[test]
    fn file_links_are_inert_inside_fences_and_external_links() {
        let body = "Check [`a.rs`](dir/b.rs#L4), `src/c.jl` and test.pl. [read.md](https://example.org)\n\n```\nignore.md\n```";
        let styled = format_reply(body, true);
        assert_eq!(styled.matches("<a href=").count(), 3);
        for file in ["dir/b.rs", "src/c.jl", "test.pl"] {
            assert!(styled.contains(&preview::file_uri(file)), "{styled}");
        }
        assert!(!format_reply(body, false).contains("jet-file:"));
    }

    #[test]
    fn replies_keep_code_and_structure_and_escape_markup() {
        let markdown = "## Review\n\n- **Done**\n\n```sh\nmake test\n```\n\n<span>text</span>";
        assert_eq!(
            format_reply(markdown, false),
            "Review\n\n• Done\n\nmake test\n\n<span>text</span>"
        );
        let pango = format_reply(markdown, true);
        assert!(pango.contains("<b>Review</b>"));
        assert!(pango.contains("<tt>make test\n</tt>"));
        assert!(pango.contains("&lt;span&gt;text&lt;/span&gt;"));
    }
}

#[cfg(test)]
#[test]
fn preserves_table_cells_and_surrounding_prose() {
    let blocks = reply_blocks(
        "First.\n\n| Tool | Purpose |\n|---|---|\n| `tmux` | **A** & B |\n\nLast.",
        &[],
    );
    let [
        ReplyBlock::Text(first),
        ReplyBlock::Table(rows),
        ReplyBlock::Text(last),
    ] = blocks.as_slice()
    else {
        panic!("expected prose, table, prose")
    };
    assert_eq!((first.as_str(), last.as_str()), ("First.", "Last."));
    assert_eq!(rows[0], ["Tool", "Purpose"]);
    assert_eq!(rows[1], ["<tt>tmux</tt>", "<b>A</b> &amp; B"]);
}
