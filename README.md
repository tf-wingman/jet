# Jet

Jet is a web, desktop and terminal workspace for AI coding tools. It currently
connects to **Codex** and **OpenCode** locally or over SSH. Save a connection for each
host, account and tool you want to use. All three clients share the same
connections, threads and model settings through a per-user Jet service.

## Run locally

On Linux, install uv, Node.js from the version in `web/.nvmrc` and
the Rust toolchain selected by this repository. Install OpenSSH for remote hosts.
The desktop build uses GTK 4.10+, libadwaita 1.4+ and WebKitGTK 6.0
with their development headers. Run the installer as your desktop user.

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

From the repository root, prepare the service and build the three clients.
Repeat these commands to replace each release in place.

```sh
uv sync --project service --locked
npm --prefix web ci
npm --prefix web run build
cargo build --locked --release -p jet -p jet-desktop
./target/release/jet
```

Use `./target/release/jet-desktop` for the desktop app. Both checkout builds
start the service from `service/.venv` if needed. It stays running in the
background so other clients can use it. If `web/dist` exists at startup,
run `service/.venv/bin/jet-service login-url` to open the web app.
Setting `JET_SOCKET` selects an externally managed service and disables
automatic startup. The browser tests use a temporary build and remove it
when the test server closes.

## Connect a coding tool

1. Choose where the tool runs. **Local** uses the machine and account running
   Jet. It does not require an SSH server. For **SSH**, first verify the host
   key and check that your OpenSSH alias or `user@host` works without a
   password prompt. Jet checks the command path and the account's login shell.
2. Start the tool on that machine.
   - **Codex** uses the app-server daemon. Sign in and run
     `codex app-server daemon start`.
   - **OpenCode** uses the OpenCode 2.x server. Run `opencode service start`.
     Supply its loopback port and the path to a password file on the Jet
     machine. The file must be owned by your user and private to that user.
3. Choose **Add host** in the web or desktop app, select **Local** or **SSH**
   and choose the coding tool. In the terminal press Ctrl-P and choose
   **Add local tool** or **Add SSH host**. Verify and save the connection.
   If a web connection test fails, **Start runtime on this host** can start
   the selected tool.
4. Open **Hosts** to browse the threads grouped by host. Jet loads all pages
   of open threads automatically. Archived or ended threads have their own
   view. Select a host's **+** to start a thread in a project directory on
   that machine. In the terminal, leave the editor with Esc, press `l` to
   open the list, and press Enter on a host or thread.

Jet checks for thread changes every 10 seconds while the client is active.
New threads appear in the list without taking focus. If a complete refresh
confirms that the selected thread disappeared, Jet opens the first thread
on that connection, giving priority to threads in the same workspace.
If the connection has no threads left, Jet returns to the host list. A failed
refresh leaves your selection in place. Drafts stay with their original thread.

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

## Reach one session over several connections

Each session belongs to a coding tool running under one account on a host.
Jet stores its unique ID on that host under
`~/.local/state/jet/session-ids/`. Jet keeps existing connection IDs for old
links and drafts. A new route to the same session shares its threads.

On the session host, add the tool as **Local**, then list its ID and create
a single-use pairing code. The code expires after ten minutes. Include
`--server` once per relay. Omit it to keep the current relay list.

```sh
jet-service connections
jet-service invite --connection "$TARGET_ID" --server https://relay.example.org
```

On the other computer, use the following command and paste the code at the
prompt. The SSH alias is optional. Use the private connection between trusted
devices to transfer the code. A paired device can send prompts, inspect files
and answer approvals in this session.

```sh
jet-service pair --label Laptop --ssh my-host
```

Jet tries the owning account's service on localhost, then forwards to it
over SSH, then tries the configured relays in order. The service on the
host must stay running. Other accounts on the same computer can run their
own service on a different `--port`. A paired client automatically checks
for a shorter path every eight seconds. If a prompt acknowledgement is
lost, Jet checks the original receipt before reporting the outcome.

Use `jet-service routes --connection "$TARGET_ID" --ssh my-host --server https://relay.example.org`
on the paired client to replace its SSH and relay settings. On the owner,
use `routes` with only the server addresses to change which relays it joins.
Review and revoke paired devices on the owner.

```sh
jet-service devices --connection "$TARGET_ID"
jet-service revoke --connection "$TARGET_ID" --device "$DEVICE_ID"
```

## Run a Jet Server

Run one relay process on a machine reachable by both the session host and
the client. Each host opens an outbound WebSocket. The relay keeps the
connections and pending replies in memory. It needs no coding tool or database.

```sh
uv run --project service --locked jet-server --host 127.0.0.1 --port 58427
```

Use `http://127.0.0.1:58427/health` for a local check. For remote clients,
put an HTTPS reverse proxy in front of that port. Forward WebSocket upgrades
and POST requests to the same process, allow request bodies up to 40 MiB and
use a read timeout above 120 seconds. Expose only the relay. The per-user
`jet-service` on port 58426 stays private.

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

## Reading replies

All clients render Markdown in live and saved replies. Include a language
such as `rust`, `ts` or `python` after an opening code fence for syntax
highlighting. Untagged, unknown and very large blocks remain readable as
plain code. Use the copy control on the web or desktop to copy the source.
The terminal respects `NO_COLOR`.

### File previews

Click a filename in a reply or a changed-file list to open it on the right.
Use the arrow beside a changed file to expand its diff. Markdown and HTML
open in **Preview**. Choose **Source** for highlighted code. Press Esc to
collapse the panel and use the thread header to reopen it.

In the terminal, leave the editor with Esc, then use Tab and Enter to select
a file. Press `v` to switch views, use the arrow or page keys to scroll,
and press `f` to hide or reopen the file. Narrow terminals show the file
at full width. HTML appears as formatted text in the terminal.

Jet reads the current file on the thread's own host. SSH previews require
`python3` on that host. Only regular UTF-8 files up to 256 KiB inside the
thread workspace can open. Jet rejects symlinks and parent-directory paths.
HTML previews show static content and inline CSS with scripts and external
resources disabled. Large or minified files may display as plain source.

## Work status and appearance

A status line above the composer shows the current turn and elapsed time.
Jet keeps the timer running when you reopen the thread. **Needs input** pauses
the animation until you answer. The moving trail shows that work is ongoing.
It does not predict how much time remains.

Use **Send** for both new prompts and follow-ups. The web and desktop apps
also accept **Ctrl+Enter**. In the terminal, use **Ctrl+S**. If the tool is
working, Jet sends the message to the active turn. A **Queued** preview
shows the next follow-up until the tool adds it to the conversation. You
can keep typing while a command finishes. Answer approvals and forms
through their own prompts.

Jet can also send a follow-up to a turn started by another client on the
same Codex app-server or OpenCode server. If a separate Codex CLI process
owns the turn, Jet can follow its saved progress but cannot send it input.
Use that CLI to steer the turn or keep a draft in Jet until it finishes.

For a separate Codex CLI session, the daemon can report an unfinished turn
as interrupted. Jet checks whether the session file is still open on the
selected host using `lsof` or `fuser`. If neither is available, Jet treats
an unfinished session updated within the last two minutes as active. Long
pauses or a crashed CLI can make that estimate inaccurate.

Open **Preferences** from the sidebar in the web app or the desktop inbox
menu. In the terminal, use **Ctrl+P → Preferences** or press `,` outside
the editor. Use the arrow keys to select a row and change its value. Press
Esc to return to the thread.

**Nyan Cat** is the default status theme. The cat bobs through a star field
with a stepped rainbow tail. Choose **Nyan Cat · Bar** to see it travel back
and forth across a full rainbow. The other options are SpaceX Super Heavy,
NASA Artemis, Space shuttle, Fighter jet, Don Quixote, Dolphin, Shark, Whale
and **Text only**. Turn off **Animations** to keep a still illustration.
Each client remembers its own preferences. The terminal draws a compact
version with colored text and block characters in one row.

### Text size and zoom

**Text size** adjusts conversation and code text in the web and desktop apps.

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
