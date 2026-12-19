use super::*;
use jet_client::coding::preview::Kind;
use unicode_width::UnicodeWidthStr;

pub(super) fn file_target(
    bounds: Rect,
    offset: usize,
    text: &str,
    range: &std::ops::Range<usize>,
) -> Option<Rect> {
    let start = range.start.max(offset);
    let end = range.end.min(offset + text.len());
    if start >= end {
        return None;
    }
    let left = text[..start - offset].width() as u16;
    let width = text[start - offset..end - offset].width() as u16;
    Some(Rect::new(
        bounds.x + left,
        bounds.y,
        width.min(bounds.width.saturating_sub(left)),
        1,
    ))
}

pub(super) fn split(
    frame: &mut Frame,
    body: Rect,
    app: &mut App,
    colors: SessionPalette,
) -> Option<Rect> {
    let view = &mut app.preview;
    if !app.reading || view.path.is_empty() || app.rail.is_some() {
        return Some(body);
    }
    let palette = colors.ink;
    if !view.visible {
        let toggle = Rect::new(
            body.right().saturating_sub(10),
            body.y.saturating_sub(1),
            10.min(body.width),
            1,
        );
        if toggle.x >= 35 {
            frame.render_widget(
                Paragraph::new("[f File]").style(palette.base().fg(palette.accent)),
                toggle,
            );
            app.targets.push(HitTarget {
                area: toggle,
                action: Action::ToggleFile,
            });
        }
        return Some(body);
    }
    let wide = body.width >= 100;
    if !wide && app.composing {
        return Some(body);
    }
    let width = if wide {
        (u32::from(body.width) * 44 / 100) as u16
    } else {
        body.width
    };
    let area = Rect::new(body.right() - width, body.y, width, body.height);
    view.area = area;
    let base = palette.base().bg(colors.reply.get(Ink::Panel));
    frame.render_widget(Block::new().style(base), area);
    rule(frame, area, colors.rule, colors.reply.get(Ink::Panel));
    let inner = inset(area, 2, 1);
    let rows = Layout::vertical([
        Constraint::Length(1),
        Constraint::Length(1),
        Constraint::Min(0),
    ])
    .split(inner);
    let header = Layout::horizontal([Constraint::Min(0), Constraint::Length(11)]).split(rows[0]);
    let name = view.path.rsplit('/').next().unwrap_or(&view.path);
    frame.render_widget(
        Paragraph::new(cell(name, header[0].width.into()))
            .style(base.fg(palette.accent).add_modifier(Modifier::BOLD)),
        header[0],
    );
    frame.render_widget(
        Paragraph::new("[Esc Close]").style(base.fg(palette.muted)),
        header[1],
    );
    app.targets.push(HitTarget {
        area: header[1],
        action: Action::ToggleFile,
    });
    let panel = rows[2];
    view.layout(usize::from(panel.width).max(1));
    if let Some(file) = &view.file {
        let controls = if file.kind == Kind::Code {
            String::new()
        } else {
            app.targets.push(HitTarget {
                area: rows[1],
                action: Action::FileMode,
            });
            if view.source {
                "[v Preview]  ".into()
            } else {
                "[v Source]  ".into()
            }
        };
        let hint = format!("{controls}{} · {} lines", file.language, view.rows.len());
        frame.render_widget(Paragraph::new(hint).style(base.fg(palette.muted)), rows[1]);
        for (i, (offset, text)) in view
            .reader
            .visible_with_offsets(panel.height.into())
            .enumerate()
        {
            let y = panel.y + i as u16;
            let band = Rect::new(panel.x, y, panel.width, 1);
            let index = view
                .rows
                .partition_point(|r| r.offset <= offset)
                .saturating_sub(1);
            if let Some(row) = view.rows.get(index) {
                for (range, key) in &row.files {
                    if let Some(area) = file_target(band, offset, text, range)
                        && let crate::Disclosure::File(_, path) = key
                    {
                        let dir = std::path::Path::new(&file.path)
                            .parent()
                            .unwrap_or(std::path::Path::new(""));
                        let path = dir.join(path).to_string_lossy().into_owned();
                        app.targets.push(HitTarget {
                            area,
                            action: Action::Disclose(crate::Disclosure::File(range.start, path)),
                        });
                    }
                }
                let line = rich_line(offset, text, &row.accents, base, colors);
                frame.render_widget(Paragraph::new(line), band);
            }
        }
    } else {
        let notice = view.error.as_deref().unwrap_or("Opening file…");
        frame.render_widget(
            Paragraph::new(jet_terminal::text::inert(notice))
                .wrap(ratatui::widgets::Wrap { trim: false })
                .style(base.fg(palette.muted)),
            panel,
        );
    }
    wide.then(|| Rect::new(body.x, body.y, body.width - width, body.height))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn hit_boxes_follow_wide_characters_and_soft_wrapping() {
        let band = Rect::new(2, 4, 20, 1);
        assert_eq!(
            file_target(band, 0, "飛 a.zig", &(4..9)),
            Some(Rect::new(5, 4, 5, 1))
        );
        assert_eq!(
            file_target(band, 6, "zig here", &(4..9)),
            Some(Rect::new(2, 4, 3, 1))
        );
        assert_eq!(file_target(band, 10, "here", &(4..9)), None);
    }
}
