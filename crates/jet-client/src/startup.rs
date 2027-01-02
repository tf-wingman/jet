//! Start the per-user service on demand when a native client opens first.

use crate::api::{Meta, ServiceClient};
use anyhow::{Context, Result, bail};
use std::io::{Error, ErrorKind};
use std::path::Path;
use std::process::Stdio;
use std::time::Duration;
use tokio::process::Command;
use tokio::time::{sleep, timeout};

pub(super) fn unavailable(error: &anyhow::Error) -> bool {
    error.chain().any(|cause| {
        cause.downcast_ref::<Error>().is_some_and(|error| {
            matches!(
                error.kind(),
                ErrorKind::NotFound | ErrorKind::ConnectionRefused
            )
        })
    })
}

fn launcher(executable: &Path) -> Result<(Command, &'static str)> {
    if let Some(resources) = executable.parent().and_then(Path::parent)
        && resources.ends_with("Contents/Resources")
    {
        let service = resources.join("bin/jet-service");
        if !service.is_file() {
            bail!("The Jet app is incomplete. Copy Jet.app from the disk image again.");
        }
        let mut command = Command::new(service);
        command
            .arg("serve")
            .arg("--web")
            .arg(resources.join("lib/jet/web"));
        return Ok((
            command,
            "Run Jet.app/Contents/Resources/bin/jet-service serve to see the error.",
        ));
    }
    // Resolve checkout builds relative to the binary, never the workspace being edited.
    if let Some(target) = executable.parent().and_then(Path::parent)
        && target.ends_with("target")
        && let Some(root) = target.parent()
        && root.join("service/src/jet/server.py").is_file()
    {
        let service = root.join("service/.venv/bin/jet-service");
        if !service.is_file() {
            bail!("Run `uv sync --project service --locked` in the Jet checkout first.");
        }
        let mut command = Command::new(service);
        command.current_dir(root).arg("serve");
        let assets = root.join("web/dist");
        if assets.join("index.html").is_file() {
            command.arg("--web").arg(assets);
        }
        return Ok((
            command,
            "Run service/.venv/bin/jet-service serve to see the error.",
        ));
    }
    #[cfg(target_os = "macos")]
    {
        bail!("Cannot find the bundled service. Run Jet from Jet.app.")
    }
    #[cfg(not(target_os = "macos"))]
    {
        let mut command = Command::new("systemctl");
        command.args(["--user", "start", "jet.service"]);
        Ok((command, "Check systemctl --user status jet.service."))
    }
}

pub(super) async fn start(client: &ServiceClient) -> Result<Meta> {
    let (mut command, hint) = launcher(&std::env::current_exe()?)?;
    // A second client may be starting at the same time. The service takes a
    // profile lock, so check the socket even if this particular launcher exits.
    let mut child = command
        .process_group(0)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .with_context(|| format!("Cannot start Jet. {hint}"))?;
    timeout(Duration::from_secs(10), async {
        loop {
            sleep(Duration::from_millis(100)).await;
            match client.metadata().await {
                Err(error) if unavailable(&error) => {
                    if let Some(status) = child.try_wait()?
                        && !status.success()
                    {
                        bail!("Jet service failed to start. {hint}");
                    }
                }
                result => return result,
            }
        }
    })
    .await
    .with_context(|| format!("Timed out starting Jet. {hint}"))?
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn start_only_for_missing_or_stale_sockets() {
        for kind in [ErrorKind::NotFound, ErrorKind::ConnectionRefused] {
            let error = anyhow::Error::new(Error::from(kind)).context("request failed");
            assert!(unavailable(&error));
        }
        assert!(!unavailable(
            &Error::from(ErrorKind::PermissionDenied).into()
        ));
        assert!(!unavailable(&anyhow::anyhow!("Unexpected API version")));
    }

    #[test]
    fn checkout_launch_is_relative_to_the_executable() -> Result<()> {
        let temp = tempfile::tempdir()?;
        let root = temp.path();
        let binary = root.join("target/debug/jet");
        fs::create_dir_all(root.join("service/src/jet"))?;
        fs::write(root.join("service/src/jet/server.py"), "")?;
        assert!(
            launcher(&binary)
                .unwrap_err()
                .to_string()
                .contains("uv sync")
        );
        let service = root.join("service/.venv/bin/jet-service");
        fs::create_dir_all(service.parent().unwrap())?;
        fs::write(&service, "")?;
        let (cmd, _) = launcher(&binary)?;
        assert_eq!(cmd.as_std().get_program(), service);
        assert_eq!(cmd.as_std().get_current_dir(), Some(root));
        assert!(cmd.as_std().get_args().eq(["serve"]));

        let assets = root.join("web/dist");
        fs::create_dir_all(&assets)?;
        fs::write(assets.join("index.html"), "")?;
        let (cmd, _) = launcher(&root.join("target/release/jet-desktop"))?;
        assert_eq!(cmd.as_std().get_program(), service);
        assert!(
            cmd.as_std()
                .get_args()
                .eq([Path::new("serve"), Path::new("--web"), &assets])
        );
        Ok(())
    }

    #[test]
    fn app_bundle_starts_its_own_service_after_relocation() -> Result<()> {
        let temporary = tempfile::tempdir()?;
        let resources = temporary
            .path()
            .join("Apps with spaces/Jet.app/Contents/Resources");
        let binary = resources.join("bin/jet");
        assert!(
            launcher(&binary)
                .unwrap_err()
                .to_string()
                .contains("incomplete")
        );
        let service = resources.join("bin/jet-service");
        fs::create_dir_all(service.parent().unwrap())?;
        fs::write(&service, "")?;
        let (command, _) = launcher(&binary)?;
        assert_eq!(command.as_std().get_program(), service);
        assert!(command.as_std().get_args().eq([
            Path::new("serve"),
            Path::new("--web"),
            &resources.join("lib/jet/web"),
        ]));
        Ok(())
    }

    #[test]
    #[cfg(not(target_os = "macos"))]
    fn installed_clients_start_the_user_unit() -> Result<()> {
        let (cmd, _) = launcher(Path::new("/home/user/.local/bin/jet"))?;
        assert_eq!(cmd.as_std().get_program(), "systemctl");
        assert!(
            cmd.as_std()
                .get_args()
                .eq(["--user", "start", "jet.service"])
        );
        Ok(())
    }

    #[test]
    #[cfg(target_os = "macos")]
    fn macos_clients_require_the_app_bundle_or_checkout() {
        let error = launcher(Path::new("/usr/local/bin/jet")).unwrap_err();
        assert!(error.to_string().contains("Run Jet from Jet.app"));
    }
}
