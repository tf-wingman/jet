//! Original pixel art shared with the browser. A loop represents activity only.
use super::CodingState;
use serde::Deserialize;
use std::collections::HashMap;
use std::sync::LazyLock;
use std::time::{SystemTime, UNIX_EPOCH};

pub const HEIGHT: i32 = 18;
pub const FRAME_MS: u64 = 100;
pub const TEXT_ONLY: &str = "plain";
pub const DEFAULT: &str = "comet";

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

pub fn rainbow_position(frame: usize, travel: usize) -> (usize, bool) {
    let backwards = frame % 120 >= 60;
    let offset = frame % 60 * travel / 60;
    (if backwards { travel - offset } else { offset }, backwards)
}

impl Scene {
    pub fn paint(&self, width: i32, frame: u64, mut pixel: impl FnMut(i32, i32, u32)) {
        if width < 64 {
            return;
        }
        let time = (frame % 240) as i32;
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
            let size = self
                .sprite
                .iter()
                .map(String::len)
                .max()
                .unwrap_or_default();
            let (offset, backwards) = rainbow_position(time as usize, width as usize - size - 2);
            let y = (HEIGHT - self.sprite.len() as i32) / 2;
            stamp(&self.sprite, |i, j, ink| {
                let x = if backwards { size as i32 - 1 - i } else { i };
                pixel(offset as i32 + 1 + x, y + j, ink);
            });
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
    pub fn observation_changed(&self, previous: Option<&Self>) -> bool {
        self.observed_revision.as_ref()
            != previous.and_then(|state| state.observed_revision.as_ref())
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
        assert_eq!(ART.scenes.len(), 9);
        assert!(scene(TEXT_ONLY).is_none());
        for item in &ART.scenes {
            let frame = |time| {
                let mut pixels = vec![];
                item.paint(120, time, |x, y, ink| {
                    assert!((-1..=120).contains(&x) && (0..HEIGHT).contains(&y));
                    pixels.push((x, y, ink));
                });
                pixels
            };
            assert!(frame(0).len() > 70);
            assert_ne!(frame(0), frame(14));
            assert_eq!(frame(0), frame(240));
        }
    }

    #[test]
    fn rainbow_fills_the_track_and_mirrors_at_each_end() {
        let scene = scene("comet").unwrap();
        for width in [64, 120] {
            let frame = |time| {
                let mut pixels = vec![0; (width * HEIGHT) as usize];
                scene.paint(width, time, |x, y, ink| {
                    pixels[(y * width + x) as usize] = ink;
                });
                pixels
            };
            let left = frame(0);
            let mut right = frame(60);
            assert_ne!(left, right);
            assert_eq!(left[(width * 8) as usize], color('G'));
            assert_eq!(left[(width * 9 - 1) as usize], color('G'));
            for row in right.chunks_mut(width as usize) {
                row.reverse();
            }
            assert_eq!(left, right);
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
