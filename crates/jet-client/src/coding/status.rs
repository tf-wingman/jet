//! Status art shared with the browser. A loop represents activity only.
use super::CodingState;
use serde::Deserialize;
use std::collections::HashMap;
use std::sync::LazyLock;
use std::time::{SystemTime, UNIX_EPOCH};

pub const HEIGHT: i32 = 18;
pub const FRAME_MS: u64 = 100;
pub const TEXT_ONLY: &str = "plain";
pub const DEFAULT: &str = "nyan";

#[derive(Deserialize)]
pub struct Scene {
    pub id: String,
    pub name: String,
    pub trail: String,
    pub sky: String,
    pub terminal: [String; 2],
    sprite: Vec<String>,
}

#[derive(Deserialize)]
pub struct Artwork {
    palette: HashMap<char, String>,
    pub scenes: Vec<Scene>,
    mill: Vec<String>,
    mill_turn: Vec<String>,
}

pub static ART: LazyLock<Artwork> = LazyLock::new(|| {
    serde_json::from_str(include_str!("../../../../assets/status-scenes.json"))
        .expect("valid bundled status artwork")
});

pub fn scene(id: &str) -> Option<&'static Scene> {
    if id == TEXT_ONLY {
        return None;
    }
    ART.scenes
        .iter()
        .find(|s| s.id == id)
        .or_else(|| ART.scenes.first())
}

pub fn color(key: char) -> u32 {
    static COLORS: LazyLock<HashMap<char, u32>> = LazyLock::new(|| {
        ART.palette
            .iter()
            .map(|(key, value)| (*key, u32::from_str_radix(value, 16).unwrap()))
            .collect()
    });
    COLORS[&key]
}

fn stamp(rows: &[String], mut pixel: impl FnMut(i32, i32, u32)) {
    for (j, row) in rows.iter().enumerate() {
        for (i, key) in row.chars().enumerate() {
            if key != '.' {
                pixel(i as i32, j as i32, color(key));
            }
        }
    }
}

pub fn nyan_step(frame: usize, distance: usize) -> i32 {
    [0, 1, 2, 1, 0, -1, -2, -1][(frame / 2).wrapping_sub(distance) % 8]
}

pub fn nyan_position(frame: usize, travel: usize, space: bool) -> (usize, bool) {
    if space {
        let drift = (frame % 80).abs_diff(40);
        return (travel * (90 - drift / 2) / 100, false);
    }
    let backwards = frame % 120 >= 60;
    let offset = frame % 60 * travel / 60;
    (if backwards { travel - offset } else { offset }, backwards)
}

impl Scene {
    /// Place the transparent square PNG over the track, centered on its leading step.
    pub fn cat(&self, width: i32, frame: u64) -> Option<(i32, i32, i32, bool)> {
        if width < 64 || !matches!(self.sky.as_str(), "space" | "rainbow") {
            return None;
        }
        let space = self.sky == "space";
        let size = if space { 21 } else { 26 };
        let (offset, backwards) = nyan_position(frame as usize, (width - size - 2) as usize, space);
        let center = HEIGHT / 2
            + if space {
                nyan_step(frame as usize, 0)
            } else {
                0
            };
        Some((offset as i32 + 1, center, size, backwards))
    }

    pub fn paint(&self, width: i32, frame: u64, mut pixel: impl FnMut(i32, i32, u32)) {
        if width < 64 {
            return;
        }
        let time = (frame % 240) as i32;
        if self.sky == "space" {
            let sky = color('N');
            for y in 0..HEIGHT {
                let inset = match y.min(HEIGHT - 1 - y) {
                    0 => 3,
                    1 => 1,
                    _ => 0,
                };
                for x in inset..width - inset {
                    pixel(x, y, sky);
                }
            }
            for i in 0..10 {
                let x = (i * 37 - time * 2).rem_euclid(width - 6) + 3;
                let y = (i * 11 + 3).rem_euclid(HEIGHT - 2) + 1;
                let ink = color(if (i + time / 2) % 3 == 0 { 'w' } else { 'm' });
                pixel(x, y, ink);
                if (i + time / 2) % 7 == 0 {
                    for d in [-1, 1] {
                        pixel(x + d, y, ink);
                        pixel(x, y + d, ink);
                    }
                }
            }
            let (left, _, _, _) = self.cat(width, frame).unwrap();
            let end = left + 7;
            for (band, key) in self.trail.chars().enumerate() {
                let ink = color(key);
                for x in 0..end {
                    let delay = (end - 1 - x) as usize / 7;
                    let y = 3 + nyan_step(time as usize, delay) + 2 * band as i32;
                    if x > 0 || (2..HEIGHT - 2).contains(&y) {
                        pixel(x, y, ink);
                        pixel(x, y + 1, ink);
                    }
                }
            }
            return;
        }
        if self.sky == "rainbow" {
            let height = self.trail.len() as i32;
            for (j, key) in self.trail.chars().enumerate() {
                let edge = (j as i32).min(height - j as i32 - 1);
                let inset = match edge {
                    0 => 3,
                    1 | 2 => 1,
                    _ => 0,
                };
                let ink = color(key);
                for x in inset..width - inset {
                    pixel(x, (HEIGHT - height) / 2 + j as i32, ink);
                }
            }
            return;
        }
        let sea = self.sky == "sea";
        let mill = self.sky == "mill";
        let limit = width - if mill { 49 } else { 39 };
        let x = limit - (time % 60 - 30).abs() * (limit - 16) / 30;
        let wave = |n: i32| [0, 1, 1, 0, 0, -1, -1, 0][(n.rem_euclid(8)) as usize];
        let y = (HEIGHT - self.sprite.len() as i32) / 2 + wave(time / 2);
        for i in 0..6 {
            let dx = (i * 29 - time * 2).rem_euclid(width);
            let dy = if sea {
                (12 + 3 * i - time / 2).rem_euclid(14) + 2
            } else {
                2 + (i * 7) % 14
            };
            let ink = color(if sea {
                'c'
            } else if mill {
                'n'
            } else {
                'm'
            });
            pixel(dx, dy, ink);
            if (i + time / 3) % 5 == 0 {
                for (a, b) in [(0, 1), (0, -1), (1, 0), (-1, 0)] {
                    pixel(dx + a, dy + b, ink);
                }
            }
        }
        for col in 0..x + 4 {
            let drift = wave((col - time * 2).div_euclid(5));
            for (index, key) in self.trail.chars().enumerate() {
                let row = if mill {
                    15
                } else {
                    9 - self.trail.len() as i32 / 2
                };
                if sea && (col + time + index as i32 * 4).rem_euclid(12) < 4 {
                    continue;
                }
                pixel(col, row + drift + index as i32, color(key));
            }
        }
        stamp(&self.sprite, |i, j, ink| pixel(x + i, y + j, ink));
        if mill {
            stamp(
                if time % 8 < 4 {
                    &ART.mill
                } else {
                    &ART.mill_turn
                },
                |i, j, ink| pixel(width - 15 + i, 2 + j, ink),
            );
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Working {
    pub label: &'static str,
    pub started_at_ms: Option<u64>,
    pub paused: bool,
}

impl CodingState {
    pub fn queued_notice(&self) -> Option<String> {
        self.queued_message.as_deref().map(|text| {
            let line = text.split_whitespace().collect::<Vec<_>>().join(" ");
            format!("Queued · {line}")
        })
    }

    pub fn observation_changed(&self, previous: Option<&Self>) -> bool {
        self.observed_revision.as_ref()
            != previous.and_then(|state| state.observed_revision.as_ref())
            || self.input_revision.as_ref()
                != previous.and_then(|state| state.input_revision.as_ref())
    }

    pub fn working(&self) -> Option<Working> {
        let mut label = match self.turn.as_ref().map(|turn| turn.state.as_str()) {
            None if self.observed_revision.is_some() => "Working",
            Some("pending" | "queued") => "Queued",
            Some("running" | "active" | "inProgress") => "Working",
            _ => return None,
        };
        let paused = self.waiting_for_input || self.requests.iter().any(|request| !request.closed);
        if paused {
            label = "Needs input";
        }
        Some(Working {
            label,
            started_at_ms: self.started_at_ms,
            paused,
        })
    }
}

impl Working {
    pub fn elapsed(self) -> Option<String> {
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .ok()?
            .as_millis() as u64;
        let secs = now.saturating_sub(self.started_at_ms?) / 1000;
        Some(format!("{}:{:02}", secs / 60, secs % 60))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn artwork_fits_the_strip_and_moves() {
        assert_eq!(ART.scenes.len(), 10);
        assert!(scene(TEXT_ONLY).is_none());
        for item in &ART.scenes {
            let frame = |time| {
                let mut pixels = vec![];
                item.paint(120, time, |x, y, ink| {
                    assert!((-1..=120).contains(&x) && (0..HEIGHT).contains(&y));
                    pixels.push((x, y, ink));
                });
                (pixels, item.cat(120, time))
            };
            assert!(frame(0).0.len() > 70);
            assert_ne!(frame(0), frame(14));
            assert_eq!(frame(0), frame(240));
        }
    }

    #[test]
    fn rainbow_fills_the_track_and_mirrors_at_each_end() {
        let scene = scene("nyan-bar").unwrap();
        for width in [64, 120] {
            let frame = |time| {
                let mut pixels = vec![0; (width * HEIGHT) as usize];
                scene.paint(width, time, |x, y, ink| {
                    pixels[(y * width + x) as usize] = ink;
                });
                pixels
            };
            let left = frame(0);
            let (x, _, size, reversed) = scene.cat(width, 0).unwrap();
            assert!(!reversed);
            assert_eq!(
                scene.cat(width, 60),
                Some((width - x - size, HEIGHT / 2, size, true))
            );
            assert_eq!(left[(width * 8) as usize], color('G'));
            assert_eq!(left[(width * 9 - 1) as usize], color('G'));
            assert_eq!(left, frame(60));
        }
    }

    #[test]
    fn stepped_trail_follows_the_cat_with_a_delay() {
        let scene = scene(DEFAULT).unwrap();
        assert_eq!(scene.name, "Nyan Cat");
        for frame in 0..240 {
            let (x, y, _, _) = scene.cat(120, frame).unwrap();
            let mut strip = [[0; 120]; HEIGHT as usize];
            scene.paint(120, frame, |x, y, ink| strip[y as usize][x as usize] = ink);
            assert_eq!(strip[(y - 6) as usize][x as usize], color('R'));
            let (_, prior, _, _) = scene.cat(120, (frame + 238) % 240).unwrap();
            assert_eq!(strip[(prior - 6) as usize][x as usize - 1], color('R'));
        }
    }

    #[test]
    fn observed_work_refreshes_on_new_content_and_completion_without_a_receipt() {
        let idle: CodingState = serde_json::from_str(r#"{"actions":["send"]}"#).unwrap();
        let mut external: CodingState = serde_json::from_str(
            r#"{"actions":[],"observed_revision":"1","started_at_ms":1234000}"#,
        )
        .unwrap();
        assert_eq!(external.working().unwrap().started_at_ms, Some(1234000));
        assert!(external.observation_changed(Some(&idle)));
        assert!(!external.observation_changed(Some(&external)));
        let first = external.clone();
        external.observed_revision = Some("2".into());
        external.waiting_for_input = true;
        assert!(external.observation_changed(Some(&first)));
        assert!(external.working().unwrap().paused);
        assert_eq!(external.working().unwrap().label, "Needs input");
        assert!(idle.observation_changed(Some(&external)));
        assert!(idle.working().is_none());
    }

    #[test]
    fn follow_up_refreshes_history_without_restarting_work() {
        let mut state: CodingState = serde_json::from_str(
            r#"{"actions":["send"],"turn":{"request_id":"one","instance_id":"a","state":"running"},
            "started_at_ms":42,"queued_message":"Also\ncheck tests"}"#,
        )
        .unwrap();
        let before = state.clone();
        assert_eq!(
            state.queued_notice().as_deref(),
            Some("Queued · Also check tests")
        );
        state.input_revision = Some("second".into());
        state.queued_message = None;
        assert!(state.observation_changed(Some(&before)));
        assert!(state.queued_notice().is_none());
        assert_eq!(state.working(), before.working());
    }

    #[test]
    fn status_depends_on_the_current_turn_and_open_requests() {
        let mut state: CodingState = serde_json::from_str(
            r#"{
            "actions":[],"turn":{"request_id":"one","instance_id":"a","state":"running"},
            "started_at_ms":42
        }"#,
        )
        .unwrap();
        assert_eq!(state.working().unwrap().label, "Working");
        state.requests.push(
            serde_json::from_str(
                r#"{
            "id":"r","request_id":"one","question_entry_id":"q","closed":false,
            "prompt":{"title":"Allow?","detail":"","choices":[]}
        }"#,
            )
            .unwrap(),
        );
        assert!(state.working().unwrap().paused);
        state.turn.as_mut().unwrap().state = "completed".into();
        assert!(state.working().is_none());
    }
}
