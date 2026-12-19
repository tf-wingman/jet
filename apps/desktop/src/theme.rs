use jet_client::coding::highlight::{Ink, Palette as ReplyPalette};
use jet_terminal::theme::{ColorDepth, Palette, THEMES};
use libadwaita::prelude::*;
use libadwaita::{ColorScheme, StyleManager, gtk};
use std::{io, path::Path};

pub const LABELS: [&str; 7] = [
    "System",
    "Material Light",
    "Material Dark",
    "Monokai Extended Light",
    "Monokai Extended Dark",
    "Solarized Light",
    "Solarized Dark",
];

pub fn load(path: Option<&Path>) -> io::Result<u32> {
    let Some(path) = path else { return Ok(0) };
    match std::fs::read_to_string(path) {
        Ok(value) => Ok(THEMES
            .iter()
            .position(|theme| *theme == value.trim())
            .map_or(0, |index| index as u32 + 1)),
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(0),
        Err(error) => Err(error),
    }
}

pub fn save(path: Option<&Path>, index: u32) -> io::Result<()> {
    let Some(path) = path else { return Ok(()) };
    if let Some(parent) = path.parent().filter(|path| !path.as_os_str().is_empty()) {
        std::fs::create_dir_all(parent)?;
    }
    std::fs::write(path, theme_id(index).unwrap_or("system"))
}

fn theme_id(index: u32) -> Option<&'static str> {
    THEMES.get(index.checked_sub(1)? as usize).copied()
}

thread_local! {
    // A one-item model lets existing Pango labels follow theme changes without
    // reloading conversations or losing the reading position.
    static REPLY_THEME: gtk::StringList = gtk::StringList::new(&["material-light"]);
}

pub fn reply_markup(label: &gtk::Label, render: impl Fn(&ReplyPalette<u32>) -> String + 'static) {
    REPLY_THEME.with(|theme| {
        let update = move |label: &gtk::Label, theme: &gtk::StringList| {
            let colors = ReplyPalette::new(&theme.string(0).unwrap());
            label.set_markup(&render(&colors));
        };
        update(label, theme);
        let weak = label.downgrade();
        let id = theme.connect_items_changed(move |theme, _, _, _| {
            if let Some(label) = weak.upgrade() {
                update(&label, theme);
            }
        });
        let id = std::cell::Cell::new(Some(id));
        let theme = theme.clone();
        label.connect_destroy(move |_| {
            if let Some(id) = id.take() {
                theme.disconnect(id);
            }
        });
    });
}

pub fn apply(provider: &gtk::CssProvider, index: u32, zoom: u32, text_size: i32) {
    let manager = StyleManager::default();
    let choice = theme_id(index);
    manager.set_color_scheme(match choice {
        Some(name) if name.ends_with("-dark") => ColorScheme::ForceDark,
        Some(_) => ColorScheme::ForceLight,
        None => ColorScheme::Default,
    });
    let name = choice.unwrap_or(if manager.is_dark() {
        "material-dark"
    } else {
        "material-light"
    });
    REPLY_THEME.with(|theme| {
        if theme.string(0).as_deref() != Some(name) {
            theme.splice(0, 1, &[name]);
        }
    });
    let reply = ReplyPalette::new(name);
    let panel = reply.get(Ink::Panel);
    let heading = reply.get(Ink::Heading);
    let colors = Palette::new(name, ColorDepth::Rgb).expect("supported theme");
    // Graphical surface colors mirror the Coding web Inbox.
    let [
        rail,
        canvas,
        prompt,
        composer,
        popup,
        edge,
        foreground,
        muted,
        selection,
        accent,
    ] = match name {
        "material-dark" => [
            "#151820", "#1b1f29", "#2a3348", "#232936", "#272c39", "#343a49", "#e7ebf4", "#adb7ca",
            "#303951", "#b2bfff",
        ],
        "monokai-light" => [
            "#f4f0e6", "#faf7ef", "#eee6dc", "#f5f0e6", "#fbf7ee", "#ddd6c8", "#292b24", "#585849",
            "#ece3d8", "#7a255b",
        ],
        "monokai-dark" => [
            "#1b1c17", "#272822", "#3a3b35", "#31332c", "#35362f", "#43443a", "#f3f3e9", "#b8b8ac",
            "#31322c", "#d6c0f5",
        ],
        "solarized-light" => [
            "#f5eed9", "#faf4e2", "#eee5ce", "#fbf5e4", "#f9f1dc", "#ded7c1", "#334b54", "#4e636a",
            "#e2dbc6", "#006b9f",
        ],
        "solarized-dark" => [
            "#00232a", "#002f39", "#1d414c", "#153943", "#123b46", "#224752", "#aabcbc", "#90a8ac",
            "#18383e", "#a9b8ff",
        ],
        _ => [
            "#f0f2f6", "#fafbfe", "#e9edf7", "#f4f6fc", "#f9faff", "#d5dce7", "#283143", "#526076",
            "#e3e7f2", "#3448a3",
        ],
    };
    let css = format!(
        r#"
        @define-color window_bg_color {rail};
        @define-color window_fg_color {foreground};
        @define-color view_bg_color {canvas};
        @define-color view_fg_color {foreground};
        @define-color headerbar_bg_color {canvas};
        @define-color headerbar_fg_color {foreground};
        @define-color accent_color {accent};
        @define-color accent_bg_color {accent};
        @define-color accent_fg_color {rail};
        @define-color error_color {error};
        window.coding {{ background: {rail}; color: {foreground}; }}
        .coding {{ font-family: Inter, "Noto Sans", sans-serif; font-size: 13px; color: {foreground}; }}
        .appearance {{ padding: 16px 22px 24px; }}
        .turn-line {{ min-height: 42px; padding: 0 7px; font-weight: 600; }}
        .turn-line .turn-light {{ color: {accent}; }}
        .turn-line.paused .turn-light {{ color: {error}; }}
        .turn-line .muted {{ font-size: 12px; font-weight: 400; color: {muted}; }}
        .turn-line.turn-sample {{ background: {composer}; border: 1px solid {edge}; padding: 6px 12px; border-radius: 10px; }}
        .coding .conversation {{ background: {canvas}; border-radius: 10px; border: 1px solid {edge}; }}
        .coding .coding-inbox, .coding .coding-inbox scrolledwindow {{ background: {rail}; }}
        .coding .coding-inbox {{ padding: 8px 2px 8px 8px; }}
        .coding .session-header {{ min-height: 44px; padding: 0 11px; }}
        .coding .file-preview {{ background: {canvas}; border-left: 1px solid {edge}; }}
        .coding .file-preview .session-header {{ min-height: 60px; }}
        .coding .file-toolbar {{ padding: 6px 12px; background: {composer}; border-top: 1px solid {edge}; border-bottom: 1px solid {edge}; }}
        .coding .file-toolbar button {{ min-width: 24px; font-size: 12px; padding: 2px 9px; min-height: 26px; }}
        .coding .file-source {{ background: #{panel:06x}; }}
        .coding .file-source .file-numbers {{ border-right: 1px solid {edge}; }}
        .coding .file-document {{ padding: 20px; }}
        .coding .inbox-header {{ min-height: 43px; padding: 0 2px; }}
        .coding .session-header button, .coding .inbox-header button {{ min-width: 27px; min-height: 27px; padding: 0 3px; border-radius: 5px; }}
        .coding .session-title, .coding .row-title {{ font-weight: 500; }}
        .coding .session-details {{ padding: 8px; }}
        .coding .inbox-action {{ min-height: 30px; padding: 0 9px; border-radius: 5px; }}
        .coding .inbox-action label, .coding .inbox-action image {{ color: {muted}; font-weight: 400; }}
        .coding .host-form {{ padding: 10px; }}
        .coding .host-form entry, .coding .host-form dropdown button {{ border-radius: 8px; min-height: 38px; }}
        .coding .host-header {{ margin: 12px 7px 0 8px; color: #{heading:06x}; font-weight: 650; }}
        .coding .host-header button {{ padding: 0; min-height: 24px; min-width: 24px; }}
        .coding .host-state {{ color: {good}; font-size: 12px; margin: 0 6px 5px 8px; }}
        .coding .host-summary {{ background: {composer}; padding: 16px; border: 1px solid {edge}; border-radius: 12px; }}
        .coding .fleet-item:hover, .coding .inbox-action:hover {{ background: {hover}; }}
        .coding .inbox-section {{ color: {muted}; font-weight: 500; margin: 16px 0 9px 11px; }}
        .coding .inbox-find, .coding .inbox-status {{ margin: 5px 7px; }}
        .coding .fleet-item {{ min-height: 52px; padding: 0 8px; margin: 0 1px; border-radius: 6px; }}
        .coding .fleet-item label, .coding .inbox-action label {{ line-height: 1; }}
        .coding .fleet-item .muted, .coding .composer-toolbar button label {{ font-weight: 400; }}
        .coding .current {{ background: {selection}; }}
        .coding .thread-glyph, .coding .thread-status {{ color: {muted}; margin-top: 1px; }}
        .coding .thread-status {{ color: {accent}; }}
        .coding .conversation .timeline {{ padding-top: 19px; }}
        .coding .timeline label {{ font-size: {code_size}px; line-height: 1.12; }}
        .coding .coding-work {{ margin: 5px 0 8px 0; }}
        .coding .coding-work > box {{ padding: 4px 8px 4px 10px; }}
        .coding .coding-work label {{ font-size: 12px; color: {muted}; }}
        .coding .coding-excerpt {{ padding: 12px 16px; background: {composer}; }}
        .coding .coding-excerpt label, .coding .timeline .reply-source {{
            font-family: monospace; font-size: {code_size}px; line-height: 1.45;
        }}
        .coding .muted {{ color: {muted}; }}
        .coding .coding-error {{ color: {error}; }}
        .coding .coding-added {{ color: {good}; }}
        .coding .conversation-entry {{ padding: 4px 0; margin: 0 0 13px 0; }}
        .coding .conversation-prompt {{ background: {prompt}; border-radius: 10px; padding: 8px 12px; margin-bottom: 18px; }}
        .coding .coding-composer {{ background: {composer}; border: 1px solid {edge}; border-radius: 10px; padding: 7px 8px; min-height: 73px; }}
        .coding .coding-input, .coding .coding-input textview, .coding .coding-input textview text {{ background: transparent; color: {foreground}; }}
        .coding .coding-input textview {{ font-size: {code_size}px; }}
        .coding .coding-input textview:focus:focus-visible {{ outline-offset: -1px; }}
        .coding .composer-toolbar > button {{ min-height: 27px; padding: 0 7px; border-radius: 5px; }}
        .coding .composer-toolbar .composer-role {{ color: {muted}; margin: 0 5px; }}
        .coding .composer-toolbar .coding-send {{ color: {rail}; background: {accent}; min-width: 26px; padding: 0 2px; }}
        .coding .composer-toolbar .coding-send:disabled {{ opacity: .55; }}
        .coding .timeline .reply-prose {{ font-size: {text_size}px; line-height: 1.38; }}
        .coding .reply-code {{ background: #{panel:06x}; border: 1px solid {edge}; border-radius: 10px; margin: 8px 0; }}
        .coding .reply-code-bar {{ border-bottom: 1px solid {edge}; padding: 4px 10px; }}
        .coding .timeline .reply-code-bar label {{ font-size: 12px; color: #{heading:06x}; font-weight: 600; }}
        .coding .reply-code-bar button {{ min-height: 25px; padding: 1px 6px; }}
        .coding .timeline .reply-source {{ padding: 12px 16px; }}
        .coding .coding-table {{ margin: 7px 0; }}
        .coding .coding-table .table-cell {{ padding: 5px 9px; border-bottom: 1px solid {edge}; }}
        .coding .coding-table .table-heading {{ color: #{heading:06x}; font-weight: 600; background: {composer}; }}
        .coding .inbox-menu > contents {{ border-radius: 6px; padding: 2px; background: {popup}; color: {foreground}; border: 1px solid {edge}; box-shadow: 0 7px 20px rgba(0,0,0,0.26); }}
        .coding .inbox-menu button, .coding .inbox-menu expander title {{ min-height: 26px; border-radius: 4px; }}
        .coding .inbox-menu expander title {{ padding: 0 8px; }}
        .coding .inbox-menu expander {{ min-width: 142px; }}
        .coding .connection-menu entry {{ min-width: 280px; }}
        /* GTK propagates :focus-visible to ancestors; :focus limits the ring to its owner. */
        .coding :focus:focus-visible {{ outline: 2px solid {accent}; outline-offset: -2px; }}
        "#,
        code_size = text_size - 1,
        hover = selection,
        error = colors.bad,
        good = colors.good,
    );
    provider.load_from_data(&scale_pixels(&css, zoom));
}

// Scale pixel dimensions together so text and its surrounding controls grow together.
fn scale_pixels(css: &str, zoom: u32) -> String {
    let mut result = String::new();
    let mut rest = css;
    while let Some(end) = rest.find("px") {
        let start = rest[..end]
            .rfind(|c: char| !c.is_ascii_digit() && c != '.')
            .map_or(0, |i| i + 1);
        result.push_str(&rest[..start]);
        if let Ok(value) = rest[start..end].parse::<f64>() {
            result.push_str(&format!("{}px", value * f64::from(zoom) / 100.0));
        } else {
            result.push_str(&rest[start..end + 2]);
        }
        rest = &rest[end + 2..];
    }
    result.push_str(rest);
    result
}

#[cfg(test)]
mod tests {
    #[test]
    fn scales_pixel_dimensions_without_changing_colors_or_relative_sizes() {
        assert_eq!(
            super::scale_pixels(
                "font: 14px; padding: 2px; color: #123; opacity: .5; line-height: 1.2;",
                150
            ),
            "font: 21px; padding: 3px; color: #123; opacity: .5; line-height: 1.2;"
        );
    }
}
