# Jet

Jet is a web, desktop and terminal workspace for AI coding tools. It currently
connects to **Codex** and **OpenCode** on SSH hosts. Save a connection for each
host, account and tool you want to use. All three clients share the same
connections, threads and model settings through a per-user Jet service.

## Run locally

On Linux, install OpenSSH, uv, Node.js from the version in `web/.nvmrc` and
the Rust toolchain selected by this repository. The desktop build uses GTK 4.10
and libadwaita 1.4 or later. Run the installer as your desktop user.

```sh
scripts/install-local --start
~/.local/bin/jet-service login-url
```

Open the one-time address printed by the second command. The web app runs at
http://127.0.0.1:58426. Run `jet` in a terminal or open **Jet** from the
application menu. Use `scripts/install-local --without-desktop --start` on a
machine without GTK. Native clients connect over a private Unix socket and
start the installed `jet.service` user unit if it is stopped.

### Run a build directly

From the repository root, prepare the service and build the native clients.

```sh
uv sync --project service --locked
cargo build --workspace --locked
./target/debug/jet
```

Use `./target/debug/jet-desktop` for the desktop app. Both checkout builds
start the service from `service/.venv` if needed. It stays running in the
background so other clients can use it. If `web/dist` exists at startup,
run `service/.venv/bin/jet-service login-url` to open the web app.
Setting `JET_SOCKET` selects an externally managed service and disables
automatic startup.

## Connect a coding tool

1. Verify that your OpenSSH alias or `user@host` works without an interactive
   password prompt. Verify the host key with OpenSSH before connecting in Jet.
   Jet looks for each tool on the SSH command path first, then in the account's
   login shell. Tools available only in interactive shells need to be on one
   of those paths.
2. Set up the coding tool on the remote account.
   - **Codex** uses the remote user's app-server daemon. Sign in on the host
     and run `codex app-server daemon start`.
   - **OpenCode** uses the remote user's OpenCode 2.x server. Run
     `opencode service start`. Jet needs its loopback port and the path to a
     file on the Jet computer containing the server password. The file must be
     owned by your user and private to that user.
3. Choose **Add SSH connection**, select the tool and enter the SSH alias.
   Verify the account, host and version before saving. The web app also offers
   **Start runtime on this host** if the connection test fails.
4. Choose **New thread**, select a connection and enter the workspace path on
   that host. You can also reopen existing threads from the tool's history.

Each connection has a stable ID. Even if two tools return the same thread ID,
Jet keeps their histories, drafts and attachments separate. Archiving a Codex
thread updates Codex. Hiding an OpenCode thread only changes its visibility in Jet.

Use **Preferences** in the web app to rename, reconnect, disable or detach a
connection. Run `jet-service connections` to list saved IDs. Both native clients
accept `--target ID --thread NATIVE_ID` to open a specific tool session.

```sh
jet-service connections
jet --target "$TARGET_ID" --thread "$THREAD_ID"
jet-service configure-connection --connection "$TARGET_ID" --registration disabled
```

Use `enabled` to verify the original account and reconnect. Adding a detached
connection again restores its ID when the host, account, tool and port match.

## Upgrade from Air Command

Close the native apps and stop the previous user service with
`systemctl --user disable --now air-command.service`. Back up the existing
configuration and state before copying them.

Move `$XDG_CONFIG_HOME/air-command/connections.json` to
`$XDG_CONFIG_HOME/jet/connections.json` and `$XDG_STATE_HOME/air-command` to
`$XDG_STATE_HOME/jet`. The default parent directories are `~/.config` and
`~/.local/state`. If Jet already has data in either destination, reconcile it
before moving anything. Update custom paths and any `AIR_COMMAND_*` environment
variables to use `JET_*`.

Run `scripts/install-local --start` and sign in with `jet-service login-url`.
At the same browser address Jet copies existing display preferences and SSH
drafts on first load, preserving any Jet values already saved.

## Zoom

Use **Zoom out**, **Reset zoom** and **Zoom in** beside the web and desktop theme
settings, or press Ctrl+-, Ctrl+0 and Ctrl++ (or Ctrl+=). The web app also accepts
the Command key. Each app remembers its own zoom from 50% to 200%. In the
terminal use your terminal emulator's font zoom.

## Develop

Start with the [connector guide](service/src/jet/connectors/README.md) to
add a coding tool. The service owns tool protocols and advertises their
capabilities to all three clients.

Run the following checks from the repository root. The browser suite uses
Chromium at `/usr/bin/chromium`.

```sh
uv run --project service --locked pytest -q service/tests
uv run --project service --locked ruff check service scripts/install-local
cargo test --workspace --locked
cargo clippy --workspace --all-targets --locked -- -D warnings
npm --prefix web ci
npm --prefix web run typecheck
npm --prefix web run lint
npm --prefix web run build
npm --prefix web test
```
