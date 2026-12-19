use super::*;
use jet_client::coding::status::{self, ART, Working};
use std::time::Duration;

pub(super) struct Line {
    pub widget: gtk::Box,
    label: gtk::Label,
    clock: gtk::Label,
    art: gtk::DrawingArea,
    state: Rc<Cell<Option<Working>>>,
    scene: Rc<Cell<Option<&'static status::Scene>>>,
    motion: Rc<Cell<bool>>,
}

impl Line {
    pub fn new() -> Self {
        let widget = gtk::Box::new(gtk::Orientation::Horizontal, 10);
        widget.add_css_class("turn-line");
        widget.set_visible(false);
        let light = text("●");
        light.add_css_class("turn-light");
        let label = text("");
        label.set_wrap(false);
        let clock = text("");
        clock.set_wrap(false);
        clock.add_css_class("monospace");
        clock.add_css_class("muted");
        widget.append(&light);
        widget.append(&label);
        widget.append(&clock);
        let art = gtk::DrawingArea::builder()
            .hexpand(true)
            .content_height(36)
            .build();
        widget.append(&art);

        let state = Rc::new(Cell::new(None::<Working>));
        let motion = Rc::new(Cell::new(false));
        let scene = Rc::new(Cell::new(status::scene(status::DEFAULT)));
        let frame = Rc::new(Cell::new(20u64));
        let current = scene.clone();
        let tick = frame.clone();
        let cat = gtk::gdk_pixbuf::Pixbuf::from_read(
            &include_bytes!("../../../../assets/nyan-cat.png")[..],
        )
        .expect("bundled Nyan Cat PNG");
        art.set_draw_func(move |_, ctx, width, height| {
            let Some(sprite) = current.get() else { return };
            let scale = if width >= 200 { 2 } else { 1 };
            ctx.translate(0., ((height - status::HEIGHT * scale) / 2) as f64);
            ctx.scale(scale as f64, scale as f64);
            let width = (width / scale).min(120);
            sprite.paint(width, tick.get(), |x, y, rgb| {
                let channel = |shift| ((rgb >> shift) & 255u32) as f64 / 255.;
                ctx.set_source_rgb(channel(16), channel(8), channel(0));
                ctx.rectangle(x as f64, y as f64, 1., 1.);
                let _ = ctx.fill();
            });
            if let Some((x, center, size, backwards)) = sprite.cat(width, tick.get()) {
                let ratio = size as f64 / cat.width() as f64;
                ctx.translate((if backwards { x + size } else { x }) as f64, center as f64);
                ctx.scale(if backwards { -ratio } else { ratio }, ratio);
                ctx.set_source_pixbuf(&cat, 0., -(cat.height() as f64) / 2.);
                ctx.source().set_filter(gtk::cairo::Filter::Good);
                let _ = ctx.paint();
            }
        });

        // Only a mapped working line or an open settings preview needs a clock.
        let timer = Rc::new(RefCell::new(None::<gtk::glib::SourceId>));
        let pending = timer.clone();
        let running = state.clone();
        let animate = motion.clone();
        let drawing = art.downgrade();
        let elapsed = clock.downgrade();
        widget.connect_map(move |_| {
            let (running, animate, frame, drawing, elapsed) = (
                running.clone(),
                animate.clone(),
                frame.clone(),
                drawing.clone(),
                elapsed.clone(),
            );
            let id =
                gtk::glib::timeout_add_local(Duration::from_millis(status::FRAME_MS), move || {
                    let (Some(art), Some(clock)) = (drawing.upgrade(), elapsed.upgrade()) else {
                        return gtk::glib::ControlFlow::Break;
                    };
                    if let Some(active) = running.get() {
                        if let Some(time) = active.elapsed()
                            && clock.text() != time
                        {
                            clock.set_text(&time);
                        }
                        if animate.get()
                            && !active.paused
                            && art.is_mapped()
                            && art.settings().is_gtk_enable_animations()
                        {
                            frame.set(frame.get().wrapping_add(1));
                            art.queue_draw();
                        }
                    }
                    gtk::glib::ControlFlow::Continue
                });
            pending.replace(Some(id));
        });
        widget.connect_unmap(move |_| {
            if let Some(id) = timer.take() {
                id.remove();
            }
        });
        Self {
            widget,
            label,
            clock,
            art,
            state,
            scene,
            motion,
        }
    }

    pub fn update(&self, state: Option<Working>) {
        if self.state.replace(state) == state {
            return;
        }
        if let Some(work) = state {
            self.label.set_text(work.label);
            self.clock.set_text(&work.elapsed().unwrap_or_default());
            if work.paused {
                self.widget.add_css_class("paused")
            } else {
                self.widget.remove_css_class("paused")
            }
        }
        self.widget.set_visible(state.is_some());
    }

    fn configure(&self, settings: &profile::Preferences) {
        self.scene.set(status::scene(&settings.status_theme));
        self.motion.set(settings.motion);
        self.art.set_visible(self.scene.get().is_some());
        self.art.queue_draw();
    }
}

fn row(label: &str, control: &impl IsA<gtk::Widget>) -> gtk::Box {
    let line = gtk::Box::new(gtk::Orientation::Horizontal, 18);
    let title = text(label);
    title.set_hexpand(true);
    control
        .as_ref()
        .update_property(&[gtk::accessible::Property::Label(label)]);
    line.append(&title);
    line.append(control);
    line
}

impl Desktop {
    pub(super) fn preferences(self: &Rc<Self>, button: &gtk::Button) {
        let path = self
            .connection
            .path
            .with_file_name("desktop-appearance.toml");
        let saved = profile::load(&path, "desktop").unwrap_or_else(|error| {
            set_status(&self.connection_label, &error.to_string(), true);
            Default::default()
        });
        self.working.configure(&saved);
        let window = adw::Window::builder()
            .transient_for(&self.window)
            .modal(true)
            .title("Preferences")
            .default_width(450)
            .hide_on_close(true)
            .build();
        let content = gtk::Box::new(gtk::Orientation::Vertical, 0);
        window.add_css_class("coding");
        content.append(&adw::HeaderBar::new());
        let panel = gtk::Box::new(gtk::Orientation::Vertical, 12);
        panel.add_css_class("appearance");
        let themes = gtk::DropDown::from_strings(&theme::LABELS);
        let font = gtk::SpinButton::with_range(11., 24., 1.);
        font.set_value(saved.text_size.clamp(11, 24) as f64);
        let zoom = gtk::Box::new(gtk::Orientation::Horizontal, 2);
        zoom.add_css_class("linked");
        self.setup_theme(&themes, &zoom, &font);
        panel.append(&row("Color theme", &themes));
        panel.append(&row("Text size", &font));
        panel.append(&row("Interface zoom", &zoom));
        panel.append(&gtk::Separator::new(gtk::Orientation::Horizontal));

        let sample = Line::new();
        sample.configure(&saved);
        sample.update(Some(Working {
            label: "Working",
            started_at_ms: None,
            paused: false,
        }));
        sample.clock.set_text("0:12");
        sample.widget.add_css_class("turn-sample");
        panel.append(&sample.widget);
        let names: Vec<_> = ART
            .scenes
            .iter()
            .map(|s| s.name.as_str())
            .chain(["Text only"])
            .collect();
        let designs = gtk::DropDown::from_strings(&names);
        let current = status::scene(&saved.status_theme)
            .and_then(|scene| ART.scenes.iter().position(|s| s.id == scene.id))
            .unwrap_or(ART.scenes.len());
        designs.set_selected(current as u32);
        panel.append(&row("Status theme", &designs));
        let motion = gtk::Switch::builder()
            .active(saved.motion)
            .valign(gtk::Align::Center)
            .build();
        panel.append(&row("Animations", &motion));
        let weak = Rc::downgrade(self);
        let persist = Rc::new(move |settings: &profile::Preferences| {
            if let Some(app) = weak.upgrade() {
                sample.configure(settings);
                app.working.configure(settings);
                if let Err(error) = profile::save(&path, "desktop", settings) {
                    set_status(&app.connection_label, &error.to_string(), true);
                }
            }
        });
        let saved = Rc::new(RefCell::new(saved));
        let (values, save) = (saved.clone(), persist.clone());
        designs.connect_selected_notify(move |dropdown| {
            let mut settings = values.borrow_mut();
            settings.status_theme = ART
                .scenes
                .get(dropdown.selected() as usize)
                .map_or(status::TEXT_ONLY, |scene| &scene.id)
                .into();
            save(&settings);
        });
        let (values, save) = (saved.clone(), persist.clone());
        motion.connect_active_notify(move |switch| {
            let mut settings = values.borrow_mut();
            settings.motion = switch.is_active();
            save(&settings);
        });
        font.connect_value_changed(move |font| {
            let mut settings = saved.borrow_mut();
            settings.text_size = font.value_as_int().into();
            persist(&settings);
        });
        content.append(&panel);
        window.set_content(Some(&content));
        button.connect_clicked(move |button| {
            if let Some(menu) = button
                .ancestor(gtk::Popover::static_type())
                .and_downcast::<gtk::Popover>()
            {
                menu.popdown();
            }
            window.present();
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[gtk::test]
    #[ignore = "requires a GTK display"]
    fn status_line_hides_when_idle_and_honors_text_only() {
        adw::init().unwrap();
        let line = Line::new();
        assert!(!line.widget.is_visible());
        let settings = profile::Preferences {
            status_theme: status::TEXT_ONLY.into(),
            motion: false,
            ..Default::default()
        };
        line.configure(&settings);
        line.update(Some(Working {
            label: "Working",
            started_at_ms: Some(1),
            paused: false,
        }));
        assert!(line.widget.is_visible());
        assert!(!line.clock.text().is_empty());
        assert!(!line.art.is_visible());
        line.configure(&Default::default());
        assert!(line.art.is_visible());
        line.update(None);
        assert!(!line.widget.is_visible());
    }
}
