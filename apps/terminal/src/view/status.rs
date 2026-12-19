//! A single-cell-high version of the pixel scenes keeps the transcript readable.
use super::*;
use jet_client::coding::status::{self, ART, Working};
use jet_terminal::theme::THEMES;
use unicode_width::UnicodeWidthStr;

impl App {
    pub(crate) fn work_status(&self) -> Option<Working> {
        if !self.reading {
            return None;
        }
        let mut turn = self.coding.as_ref()?.working()?;
        if self.live.unavailable.is_some() && !self.live.connected {
            turn.label = "Reconnecting";
            turn.paused = true;
        }
        Some(turn)
    }

    pub(crate) fn adjust_appearance(&mut self, row: usize, delta: isize) {
        self.appearance = Some(row);
        let next =
            |index: usize, len: usize| (index as isize + delta).rem_euclid(len as isize) as usize;
        match row {
            0 => {
                let index = THEMES
                    .iter()
                    .position(|theme| *theme == self.settings.theme)
                    .unwrap_or(0);
                self.settings.theme = THEMES[next(index, THEMES.len())].into();
                self.saved.theme.clone_from(&self.settings.theme);
            }
            1 => {
                let index = status::scene(&self.settings.status_theme)
                    .and_then(|saved| ART.scenes.iter().position(|scene| scene.id == saved.id))
                    .unwrap_or(ART.scenes.len());
                let chosen = ART.scenes.get(next(index, ART.scenes.len() + 1));
                self.settings.status_theme =
                    chosen.map_or(status::TEXT_ONLY, |scene| &scene.id).into();
                self.saved
                    .status_theme
                    .clone_from(&self.settings.status_theme);
            }
            2 => {
                self.settings.motion = !self.settings.motion;
                self.saved.motion = self.settings.motion;
            }
            _ => return,
        }
        self.save_preferences();
    }

    pub(crate) fn animation_delay(&self) -> Option<std::time::Duration> {
        let preview = self.appearance.is_some();
        let active = self.work_status();
        if !preview && active.is_none() {
            return None;
        }
        let moving = self.settings.motion
            && self.settings.status_theme != status::TEXT_ONLY
            && (preview || active.is_some_and(|turn| !turn.paused));
        if moving {
            Some(std::time::Duration::from_millis(status::FRAME_MS))
        } else {
            active.map(|_| std::time::Duration::from_secs(1))
        }
    }
}

fn line(
    app: &App,
    colors: SessionPalette,
    width: usize,
    label: &'static str,
    elapsed: &str,
    paused: bool,
) -> Line<'static> {
    let ink = colors.ink;
    let bold = Style::new().add_modifier(Modifier::BOLD);
    let mut spans = vec![
        Span::styled(
            if paused { "◷ " } else { "● " },
            bold.fg(if paused { ink.bad } else { ink.accent }),
        ),
        Span::styled(label, bold.fg(ink.foreground)),
        Span::styled(format!("  {elapsed}  "), Style::new().fg(ink.muted)),
    ];
    let Some(scene) = status::scene(&app.settings.status_theme) else {
        return Line::from(spans);
    };
    let frame = if app.settings.motion && !paused {
        (app.animation_started.elapsed().as_millis() / u128::from(status::FRAME_MS) % 240) as usize
    } else {
        20
    };
    let subject = &scene.terminal[usize::from(frame % 12 == 0)];
    let remaining = width.saturating_sub(spans.iter().map(Span::width).sum::<usize>());
    let mill = scene.sky == "mill";
    let room = remaining
        .saturating_sub(subject.width() + if mill { 3 } else { 0 })
        .min(27);
    if matches!(scene.sky.as_str(), "space" | "rainbow") && room >= 4 {
        let space = scene.sky == "space";
        let columns = (room + subject.width()).min(remaining);
        let pastry = columns >= subject.width() + 9;
        let size = subject.width() + if pastry { 5 } else { 0 };
        let (offset, backwards) = status::nyan_position(frame, columns - size, space);
        let gradient = scene.trail.as_bytes();
        for col in 0..columns {
            if col == offset {
                let face = Span::styled(subject.clone(), bold.fg(ink.foreground));
                if pastry {
                    let crust = bold.fg(convert(0xffca79, colors.depth));
                    let icing = bold
                        .fg(convert(0xd70087, colors.depth))
                        .bg(convert(0xffafd7, colors.depth));
                    let mut cat = [
                        Span::styled("∿", bold.fg(ink.muted)),
                        Span::styled("▐", crust),
                        Span::styled("∷∷", icing),
                        Span::styled("▌", crust),
                        face,
                    ];
                    if backwards {
                        cat.reverse();
                    }
                    spans.extend(cat);
                } else {
                    spans.push(face);
                }
            } else if space && col < offset {
                let key = gradient[col * gradient.len() / offset] as char;
                let step = status::nyan_step(frame, (offset - 1 - col) / 2);
                let mark = ["▔", "▀", "━", "▄", "▁"][(step + 2) as usize];
                spans.push(Span::styled(
                    mark,
                    bold.fg(convert(status::color(key), colors.depth)),
                ));
            } else if space && col >= offset + size {
                let mark = if (col + frame / 2) % 5 == 0 {
                    "✦"
                } else {
                    " "
                };
                spans.push(Span::styled(mark, bold.fg(ink.muted)));
            } else if col < offset || col >= offset + size {
                let key = gradient[col * gradient.len() / columns] as char;
                let color = convert(status::color(key), colors.depth);
                spans.push(Span::styled("━", bold.fg(color)));
            }
        }
        return Line::from(spans);
    }
    if room >= 4 {
        let length = room - ((frame % 60).abs_diff(30) * (room - 4) / 30);
        let trail = scene.trail.as_bytes();
        for n in 0..length {
            let key = trail[n * trail.len() / length] as char;
            let color = convert(status::color(key), colors.depth);
            let mark = match scene.sky.as_str() {
                "sea" => ["~", "∿", "≈", "∿"][(n + frame / 2) % 4],
                "mill" => {
                    if (n + frame) % 3 == 0 {
                        "·"
                    } else {
                        " "
                    }
                }
                _ => {
                    if (n + frame) % 7 == 0 {
                        "╍"
                    } else {
                        "━"
                    }
                }
            };
            spans.push(Span::styled(mark, Style::new().fg(color)));
        }
        spans.push(Span::styled(subject.clone(), bold.fg(ink.accent)));
        if mill {
            spans.push(Span::raw(" ".repeat(room - length + 1)));
            spans.push(Span::styled(
                if frame % 8 < 4 { "✣" } else { "✥" },
                bold.fg(ink.muted),
            ));
        }
    }
    Line::from(spans)
}

pub(super) fn draw(
    frame: &mut Frame,
    area: Rect,
    app: &mut App,
    colors: SessionPalette,
    turn: Working,
) {
    let elapsed = turn.elapsed().unwrap_or_default();
    let indicator = line(
        app,
        colors,
        area.width.into(),
        turn.label,
        &elapsed,
        turn.paused,
    );
    frame.render_widget(Paragraph::new(indicator).style(colors.ink.base()), area);
    app.targets.push(HitTarget {
        area,
        action: Action::Preferences,
    });
}

pub(super) fn preferences(
    frame: &mut Frame,
    bounds: Rect,
    app: &mut App,
    colors: SessionPalette,
    selected: usize,
) {
    let width = bounds.width.saturating_sub(2).min(60);
    let height = bounds.height.min(12);
    let area = Rect::new(
        bounds.x + (bounds.width - width) / 2,
        bounds.y + (bounds.height - height) / 3,
        width,
        height,
    );
    let ink = Palette {
        background: colors.popup,
        ..colors.ink
    };
    frame.render_widget(Clear, area);
    frame.render_widget(Block::new().style(ink.base()), area);
    app.targets.clear();
    let inner = inset(area, 2, 2);
    let row = |index: u16| {
        Rect::new(
            inner.x,
            inner.y + index.min(height),
            inner.width,
            u16::from(index < height),
        )
    };
    let header = if inner.width > 36 {
        "Preferences    ← → change   Esc close"
    } else {
        "Preferences"
    };
    frame.render_widget(
        Paragraph::new(header).style(ink.base().fg(ink.accent).add_modifier(Modifier::BOLD)),
        row(1),
    );
    app.targets.push(HitTarget {
        area: row(1),
        action: Action::Preferences,
    });
    let scene = status::scene(&app.settings.status_theme).map_or("Text only", |s| s.name.as_str());
    let entries = [
        ("Color theme", app.settings.theme.as_str()),
        ("Status theme", scene),
        ("Animations", if app.settings.motion { "On" } else { "Off" }),
    ];
    for (i, (label, value)) in entries.iter().enumerate() {
        let area = row(3 + i as u16);
        let style = if i == selected {
            ink.selected()
        } else {
            ink.base()
        };
        let spacing = (area.width as usize)
            .saturating_sub(label.width() + value.width() + 6)
            .max(1);
        let text = format!(" {label}{}‹ {value} ›", " ".repeat(spacing));
        frame.render_widget(Paragraph::new(text).style(style), area);
        let arrow = (label.width() + spacing) as u16;
        app.targets.push(HitTarget {
            area: Rect::new(area.x + arrow, area.y, 3, area.height).intersection(area),
            action: Action::Appearance(i, -1),
        });
        app.targets.push(HitTarget {
            area,
            action: Action::Appearance(i, 1),
        });
    }
    let preview = line(app, colors, inner.width.into(), "Working", "0:12", false);
    frame.render_widget(Paragraph::new(preview).style(ink.base()), row(7));
    frame.render_widget(
        Paragraph::new("Font size and zoom follow your terminal settings.")
            .style(ink.base().fg(ink.muted)),
        row(9),
    );
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::session::Options;
    use clap::Parser;

    #[test]
    fn preferences_cycle_and_persist_without_redrawing_idle_threads() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("jet.toml");
        let load = || {
            App::new(Options::parse_from([
                "jet",
                "--config",
                path.to_str().unwrap(),
            ]))
            .unwrap()
        };
        let mut app = load();
        let colors = SessionPalette::new("material-dark", ColorDepth::Rgb).unwrap();
        for width in [28, 40, 80] {
            let strip = line(&app, colors, width, "Working", "0:42", true);
            assert_eq!(strip.width(), width.min(49));
            assert!(strip.to_string().contains("^•ᴥ•^"));
            if width >= 40 {
                assert!(strip.to_string().contains("▐∷∷▌"));
            }
        }
        assert!(app.animation_delay().is_none());
        app.adjust_appearance(1, 1);
        assert_eq!(app.settings.status_theme, "nyan-bar");
        app.adjust_appearance(1, 1);
        assert_eq!(app.settings.status_theme, "heavy");
        assert!(app.animation_delay().is_some());
        app.adjust_appearance(2, 1);
        assert!(app.animation_delay().is_none());
        let saved = load();
        assert_eq!(saved.settings.status_theme, "heavy");
        assert!(!saved.settings.motion);
        app.adjust_appearance(1, -1);
        app.adjust_appearance(1, -1);
        app.adjust_appearance(1, -1);
        assert_eq!(app.settings.status_theme, status::TEXT_ONLY);
        let colors = SessionPalette::new("material-dark", ColorDepth::Monochrome).unwrap();
        let text = line(&app, colors, 30, "Working", "0:42", false);
        assert_eq!(text.to_string().trim(), "● Working  0:42");
        for scene in &ART.scenes {
            app.settings.status_theme.clone_from(&scene.id);
            let compact = line(&app, colors, 40, "Working", "0:42", false);
            assert!(compact.width() <= 40);
            assert!(compact.to_string().contains(&scene.terminal[0]));
        }
    }
}
