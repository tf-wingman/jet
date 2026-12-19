# Jet

Jet opens coding sessions from Codex and OpenCode on your SSH hosts.
You can add a Wingman cluster to use its managed threads and history.

## Run locally

On Linux, install OpenSSH, uv, Node.js from the version in `web/.nvmrc` and the
Rust toolchain selected by this repository. The desktop build uses GTK 4.10 and
libadwaita 1.4 or later. Run the installer as your desktop user.

```sh
scripts/install-local --start
~/.local/bin/jet-service login-url
```

Open the one-time address printed by the second command. The service binds to
http://127.0.0.1:58426. Run `jet` in a terminal or start **Jet**
from the application menu for the native desktop. Use `--without-desktop` on
a machine without GTK. Use `--without-wingman` when you only want SSH targets.

### Upgrade from Air Command

Close the native apps and stop the old service before installing Jet:

```sh
systemctl --user disable --now air-command.service
```

With the service stopped, move `$XDG_CONFIG_HOME/air-command` to
`$XDG_CONFIG_HOME/jet` and `$XDG_STATE_HOME/air-command` to `$XDG_STATE_HOME/jet`.
The defaults are `~/.config` and `~/.local/state`. If a Jet directory already
exists, back up both directories and reconcile their contents before proceeding.
In copied native profile TOML files, rename `[profiles.PROFILE.air_command]`
sections to `[profiles.PROFILE.jet]` for each profile. Update custom paths,
`AIR_COMMAND_*` environment variables to `JET_*`, and web configuration from
`window.AIR_COMMAND_CONFIG` to `window.JET_CONFIG`.

Run `scripts/install-local --start` after moving the data. Jet uses the same
browser address and copies existing preferences and drafts on first load,
preserving any Jet values already saved. Sign in again with
`jet-service login-url`. Existing Wingman browser export files remain supported.
Remove the old binaries, `air-command.service` unit and
`org.aircommand.AirCommand.desktop` launcher after verifying the new installation.

## Connect to a host

Add the host using its existing OpenSSH alias or `user@host`. Verify the host
key using OpenSSH first. Jet uses the account and credentials already
configured on that machine.

- **Codex** uses the remote user's Codex app-server daemon. Sign in with Codex on
  the host and start the daemon with `codex app-server daemon start`.
- **OpenCode** uses the remote user's OpenCode 2.x background server. Start it
  with `opencode service start`. Enter its loopback port and the path to a
  private file containing the service password on the Jet computer.
  The password file must be owned by your user and readable only by that user.

Use **New thread** to choose the connection and its remote working directory.
Jet uses the provider's native history. SSH hosts, provider accounts,
and thread IDs stay bound to that connection when you switch threads.
If a connection test finds the remote runtime stopped, use **Start runtime on
this host** and verify the account and version before saving.

## Connect to a cluster

From the web Inbox, add a Wingman cluster using its Hangar API base. Add
Formation and File Store API bases to enable their actions on cluster threads.
Provide the cluster CA as a local file if the service uses private certificates.

The native connection dialog also accepts an existing Hangar HTTPS API base.
Clear that field to return to the Jet SSH service. Native clients
share the local service's SSH connection list.

## Develop

Run `cargo test --workspace --locked` from this repository, the lint,
type-check and browser suites from `web/`, and
`uv run --project service --locked pytest service/tests` from the repository.
The migration plan records the original client revision and cutover checks.

### Import a Wingman profile

```sh
~/.local/bin/jet-service import-wingman --preview
~/.local/bin/jet-service import-wingman
```

Jet verifies the old connection and reuses a saved connection with the
same cluster identity. It writes an independent native profile and preserves any
existing edits. The command prints the path for use with `--config`.
Use `~/.local/bin/jet-service connections` to look up a saved ID.
Both native clients accept `--url cluster:ID` for a saved cluster.
To open a particular native session from a saved connection, use
`--target ID --thread NATIVE_ID` with either native client.

Use **Preferences** in the browser to rename, reconnect, disable, or detach a
saved connection. Native clients also share changes made with
`jet-service configure-connection --connection ID --registration disabled`.
Choose `enabled` to verify the original provider and reconnect. A detached
connection keeps its identity for recovery if you add the same provider again.

## Zoom

The web and desktop apps have **Zoom out**, **Reset zoom**, and **Zoom in**
controls beside their theme settings. Use Ctrl++ (or Ctrl+=), Ctrl+-, and Ctrl+0
from anywhere, including the message editor. Web also accepts the Command key.
Zoom ranges from 50% to 200% and is remembered independently by each app.

The terminal app uses your terminal emulator's font zoom and redraws its full
screen when the cell grid changes. In Konsole, use Ctrl++ and Ctrl+- to zoom
and Ctrl+0 to reset. In Kitty, use Ctrl+Shift++ and Ctrl+Shift+- to zoom and
Ctrl+Shift+Backspace to reset (default bindings; custom terminal shortcuts take precedence). No remote
control or terminal configuration changes are needed.
