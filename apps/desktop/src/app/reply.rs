use super::{text, work::WorkRow};
use crate::theme;
use jet_client::coding::highlight::{Ink, Palette, highlight};
use jet_client::coding::transcript::{Entry, ReplyBlock, reply_blocks};
use libadwaita::{gtk, prelude::*};
use std::fmt::Write;
use std::rc::Rc;

pub(super) fn append_entry_content(panel: &gtk::Box, entry: &Entry, work: Option<Rc<WorkRow>>) {
    if !entry.reply() {
        let label = text(entry.content());
        label.set_selectable(true);
        panel.append(&label);
        return;
    }
    let paths = entry.work.as_ref().map_or(&[][..], |w| w.paths.as_slice());
    append_reply(panel, entry.content(), paths, work);
}

pub(super) fn append_reply(
    panel: &gtk::Box,
    markdown: &str,
    paths: &[String],
    work: Option<Rc<WorkRow>>,
) {
    let paths: Rc<[String]> = paths.into();
    let work = work.as_ref().map(Rc::downgrade);
    let label = |markup: &str| {
        let label = text("");
        label.add_css_class("reply-prose");
        let markup = markup.to_owned();
        theme::reply_markup(&label, move |colors| prose(&markup, colors));
        label.set_selectable(true);
        if let Some(work) = work.clone() {
            let paths = Rc::clone(&paths);
            label.connect_activate_link(move |_, uri| {
                if let Some(index) = uri
                    .strip_prefix("jet-work:")
                    .and_then(|i| i.parse::<usize>().ok())
                    && let Some(path) = paths.get(index)
                    && let Some(work) = work.upgrade()
                {
                    work.reveal(path.clone());
                }
                gtk::glib::Propagation::Stop
            });
        }
        label
    };
    for block in reply_blocks(markdown, &paths) {
        match block {
            ReplyBlock::Text(markup) => panel.append(&label(&markup)),
            ReplyBlock::Code { language, source } => panel.append(&code_block(&language, source)),
            ReplyBlock::Table(rows) => {
                let grid = gtk::Grid::builder().hexpand(true).build();
                grid.add_css_class("coding-table");
                for (index, row) in rows.iter().enumerate() {
                    for (column, cell) in row.iter().enumerate() {
                        let cell = label(cell);
                        cell.add_css_class("table-cell");
                        cell.set_valign(gtk::Align::Fill);
                        cell.set_yalign(0.0);
                        cell.set_hexpand(column + 1 == row.len());
                        if index == 0 {
                            cell.add_css_class("table-heading");
                        }
                        grid.attach(&cell, column as i32, index as i32, 1, 1);
                    }
                }
                panel.append(&grid);
            }
        }
    }
}

// Only formatter-produced tags can match here. User text has already been escaped.
fn prose(markup: &str, colors: &Palette<u32>) -> String {
    let mut text = markup
        .replace("<big><b>", "<big>")
        .replace("</b></big>", "</big>");
    for (tag, role, style) in [
        ("big", Ink::Heading, "size='larger' weight='bold'"),
        ("b", Ink::Strong, "weight='bold'"),
        ("i", Ink::Emphasis, "style='italic'"),
        ("u", Ink::Function, "underline='single'"),
        ("tt", Ink::Inline, "font_family='monospace'"),
        ("s", Ink::Comment, "strikethrough='true'"),
    ] {
        if text.contains(&format!("<{tag}>")) {
            text = text
                .replace(
                    &format!("<{tag}>"),
                    &format!("<span foreground='#{:06x}' {style}>", colors.get(role)),
                )
                .replace(&format!("</{tag}>"), "</span>");
        }
    }
    text
}

fn syntax(language: &str, source: &str, colors: &Palette<u32>) -> String {
    let mut markup = String::new();
    for (role, token) in highlight(language, source.strip_suffix('\n').unwrap_or(source)) {
        let token = gtk::glib::markup_escape_text(token);
        if let Some(role) = role {
            let style = if role == Ink::Comment {
                "style='italic'"
            } else {
                ""
            };
            let _ = write!(
                markup,
                "<span foreground='#{:06x}' {style}>{token}</span>",
                colors.get(role)
            );
        } else {
            markup.push_str(&token);
        }
    }
    markup
}

fn code_block(language: &str, source: String) -> gtk::Box {
    let panel = gtk::Box::new(gtk::Orientation::Vertical, 0);
    panel.add_css_class("reply-code");
    let bar = gtk::Box::new(gtk::Orientation::Horizontal, 8);
    bar.add_css_class("reply-code-bar");
    let title = text(if language.is_empty() {
        "text"
    } else {
        language
    });
    title.set_hexpand(true);
    title.set_ellipsize(gtk::pango::EllipsizeMode::End);
    title.set_wrap(false);
    bar.append(&title);
    let copy = gtk::Button::from_icon_name("edit-copy-symbolic");
    copy.set_tooltip_text(Some("Copy code"));
    copy.add_css_class("flat");
    bar.append(&copy);
    panel.append(&bar);

    let code = gtk::Label::builder().selectable(true).xalign(0.).build();
    code.add_css_class("reply-source");
    let language = language.to_owned();
    let source: Rc<str> = source.into();
    let content = Rc::clone(&source);
    theme::reply_markup(&code, move |colors| syntax(&language, &content, colors));
    copy.connect_clicked(move |button| {
        button.clipboard().set_text(&source);
        button.set_icon_name("object-select-symbolic");
        let weak = button.downgrade();
        gtk::glib::timeout_add_seconds_local_once(2, move || {
            if let Some(button) = weak.upgrade() {
                button.set_icon_name("edit-copy-symbolic");
            }
        });
    });
    let scroll = gtk::ScrolledWindow::builder()
        .hexpand(true)
        .propagate_natural_height(true)
        .max_content_height(480)
        .child(&code)
        .build();
    panel.append(&scroll);
    panel
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn styled_pango_is_valid_across_themes_and_literal_markup_stays_inert() {
        for name in jet_terminal::theme::THEMES {
            let colors = Palette::new(name);
            let body = jet_client::coding::transcript::format_reply(
                "## Header\n\n**Bold *nested*** & <tt>input</tt>",
                true,
            );
            let markup = prose(&body, &colors);
            let (_, text, _) = gtk::pango::parse_markup(&markup, '\0').unwrap();
            assert!(text.contains("Bold nested & <tt>input</tt>"));
            let source = "let n = 4 < 5 && true;";
            let markup = syntax("rs", source, &colors);
            assert!(markup.contains(&format!("#{:06x}", colors.get(Ink::Number))));
            assert_eq!(gtk::pango::parse_markup(&markup, '\0').unwrap().1, source);
        }
    }
}
