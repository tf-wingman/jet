//! Local client preferences with atomic, serialized profile updates.

use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::fs::{self, File, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use toml_edit::{DocumentMut, value};

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(default)]
pub struct Preferences {
    pub theme: String,
    pub mouse: bool,
    pub motion: bool,
    pub status_theme: String,
    pub text_size: i64,
}

impl Default for Preferences {
    fn default() -> Self {
        Self {
            theme: "material-dark".into(),
            mouse: true,
            motion: true,
            status_theme: crate::coding::status::DEFAULT.into(),
            text_size: 15,
        }
    }
}

#[derive(Default, Deserialize)]
struct ClientConfig {
    #[serde(default)]
    profiles: BTreeMap<String, BTreeMap<String, Preferences>>,
}

pub fn default_path() -> Result<PathBuf> {
    Ok(dirs::config_dir()
        .context("Cannot determine the user's configuration directory")?
        .join("jet/clients.toml"))
}

pub fn load(path: &Path, profile: &str) -> Result<Preferences> {
    let text = match fs::read_to_string(path) {
        Ok(text) => text,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(Default::default()),
        Err(error) => return Err(error).context("Read local preference profiles"),
    };
    let mut config: ClientConfig =
        toml_edit::de::from_str(&text).context("Invalid preference profile TOML")?;
    Ok(config
        .profiles
        .get_mut(profile)
        .and_then(|services| services.remove("jet"))
        .unwrap_or_default())
}

pub fn save(path: &Path, profile: &str, settings: &Preferences) -> Result<()> {
    let directory = path
        .parent()
        .filter(|parent| !parent.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    fs::create_dir_all(directory).context("Create local client configuration directory")?;
    let lock_path = path.with_extension("toml.lock");
    let lock = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(lock_path)
        .context("Open preference profile lock")?;
    lock.lock().context("Lock preference profiles")?;
    let source = match fs::read_to_string(path) {
        Ok(text) => text,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => String::new(),
        Err(error) => return Err(error).context("Read preference profile before saving"),
    };
    let mut document: DocumentMut = source.parse().context("Invalid preference profile TOML")?;
    let _: ClientConfig = toml_edit::de::from_str(&source)
        .context("Connection profiles have an invalid structure")?;
    let target = &mut document["profiles"][profile]["jet"];
    if target.is_none() {
        *target = toml_edit::Item::Table(toml_edit::Table::new());
    }
    let table = target
        .as_table_like_mut()
        .context("Service profile must be a TOML table")?;
    table.insert("theme", value(&settings.theme));
    table.insert("mouse", value(settings.mouse));
    table.insert("motion", value(settings.motion));
    table.insert("status_theme", value(&settings.status_theme));
    table.insert("text_size", value(settings.text_size.clamp(11, 24)));
    let mut temporary = tempfile::NamedTempFile::new_in(directory)?;
    if let Ok(metadata) = path.metadata() {
        temporary
            .as_file()
            .set_permissions(metadata.permissions())?;
    }
    temporary.write_all(document.to_string().as_bytes())?;
    temporary.as_file().sync_all()?;
    temporary
        .persist(path)
        .context("Publish preference profiles atomically")?;
    File::open(directory)?.sync_all()?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn concurrent_profile_saves_preserve_each_other_and_operator_comments() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("clients.toml");
        fs::write(&path, "# Operator comment\n[other]\nkeep = true\n").unwrap();
        let workers: Vec<_> = ["dark", "light"]
            .into_iter()
            .map(|profile| {
                let path = path.clone();
                std::thread::spawn(move || {
                    save(
                        &path,
                        profile,
                        &Preferences {
                            theme: profile.into(),
                            ..Default::default()
                        },
                    )
                    .unwrap();
                })
            })
            .collect();
        for worker in workers {
            worker.join().unwrap();
        }
        for profile in ["dark", "light"] {
            assert_eq!(load(&path, profile).unwrap().theme, profile);
        }
        let text = fs::read_to_string(path).unwrap();
        assert!(text.contains("# Operator comment"));
        assert!(text.contains("keep = true"));
    }

    #[test]
    fn older_profiles_keep_their_theme_and_gain_status_preferences() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("clients.toml");
        fs::write(&path, "[profiles.dev.jet]\ntheme = 'solarized-dark'\n").unwrap();
        let mut current = load(&path, "dev").unwrap();
        assert_eq!(current.status_theme, "comet");
        current.status_theme = "whale".into();
        current.motion = false;
        current.text_size = 18;
        save(&path, "dev", &current).unwrap();
        let round_trip = load(&path, "dev").unwrap();
        assert_eq!(round_trip.theme, "solarized-dark");
        assert_eq!(round_trip.status_theme, "whale");
        assert!(!round_trip.motion);
        assert_eq!(round_trip.text_size, 18);
    }

    #[test]
    fn invalid_profiles_survive_a_rejected_save() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("clients.toml");
        let original = "profiles = 'invalid'\n";
        fs::write(&path, original).unwrap();
        assert!(save(&path, "default", &Default::default()).is_err());
        assert_eq!(fs::read_to_string(path).unwrap(), original);
    }
}
