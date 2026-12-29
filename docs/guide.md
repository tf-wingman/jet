# Jet guide

[Back to Jet](../README.md) · [Quick start](../README.md#run-locally)

- **Setup** — [Install](#install-for-your-account) · [Run from source](#run-a-build-directly) · [Upgrade from Air Command](#upgrade-from-air-command)
- **Sessions** — [Connect a tool](#connect-a-coding-tool) · [Manage sessions](#manage-sessions) · [Manage tools](#manage-tools-across-sessions)
- **Routes** — [Pair a device](#pair-a-device) · [Use two relays](#pair-from-a-terminal) · [Revoke access](#change-routes-or-revoke-a-device) · [Host a relay](#run-a-jet-server)
- **Threads** — [Follow-ups](#send-a-follow-up) · [Commands](#thread-commands) · [Git changes](#review-changes) · [Terminal and browser](#terminal-and-browser) · [File previews](#file-previews)
- **Reference** — [Local addresses](#local-addresses) · [Appearance](#appearance) · [Zoom](#text-size-and-zoom) · [Development checks](#development-checks)

## Install for your account

Run commands from the repository root on Linux. Use a login with a systemd
user manager. The installer uses uv for Python 3.14+, the Node.js version
in **[web/.nvmrc](../web/.nvmrc)** and stable Rust 1.100 or later. For SSH
sessions, install OpenSSH. For the desktop app, install the development
headers for GTK 4.10+, libadwaita 1.4+ and WebKitGTK 6.0.

```sh
scripts/install-local --start
~/.local/bin/jet-service login-url
```

Open the one-time address printed by the second command. If port 58426 is
busy on first start, Jet picks and remembers a free port for this account.
Run `jet` in a terminal or open **Jet** from the application menu.
Use `scripts/install-local --without-desktop --start` on a machine
without GTK.

Native clients connect over a private Unix socket and start the installed
`jet.service` user unit if it is stopped. Keep the checkout in place. The
service uses its Python environment and serves the files in `web/dist`.
The examples below assume `~/.local/bin` is on your `PATH`.

### Local addresses

- **Jet web app on its default port**<br>
  http://127.0.0.1:58426
- **Jet Server health check on the relay machine**<br>
  http://127.0.0.1:58427/health
- **Development server on the client in the tour**<br>
  http://localhost:3000

## Run a build directly

From the repository root, prepare the service and build the three clients.
Repeat these commands to replace each release in place.

```sh
uv sync --project service --locked
npm --prefix web ci
npm --prefix web run build
cargo build --locked --release \
  -p jet -p jet-desktop
./target/release/jet
```

Use `./target/release/jet-desktop` for the desktop app. Both checkout builds
start the service from `service/.venv` if needed. It stays running in the
background so other clients can use it. If `web/dist` exists at startup,
run `service/.venv/bin/jet-service login-url` to open the web app.
Setting `JET_SOCKET` selects an externally managed service and disables
automatic startup.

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

## Connect a coding tool

A **session** is one tool running under one account on one machine.
`dev@atlas:Codex` and `dev@atlas:OpenCode` have separate thread lists.
Each includes conversations started in Jet and in the tool itself.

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
3. Choose **Add session** in the web or desktop app, select **Local** or **SSH**
   and choose the coding tool. In the terminal press Ctrl-P and choose
   **Add local session** or **Add SSH session**. Verify and save the connection.
   If a web connection test fails, **Start runtime on this host** can start
   the selected tool.
4. Open **Sessions** to browse threads by account, machine and tool. Jet loads
   all pages of open threads automatically. Archived or ended threads have their own
   view. Select a session's **+** to start a thread in a project directory on
   that machine. In the terminal, leave the editor with Esc, press `l` to
   open the list, and press Enter on a session or thread.

### Manage sessions

Jet checks for thread changes every 10 seconds while the client is active.
New threads appear in the list without taking focus. If a complete refresh
confirms that the selected thread disappeared, Jet opens the first thread
in that session, giving priority to threads in the same workspace.
If the session has no threads left, Jet returns to the session list. A failed
refresh leaves your selection in place. Drafts stay with their original thread.

Each session has a stable ID. Even if two tools return the same thread ID,
Jet keeps their histories, drafts and attachments separate. Archiving a Codex
thread updates Codex. Hiding an OpenCode thread only changes its visibility in Jet.

Use **Session settings** in the web app to rename, reconnect, disable or
detach a session. Run `jet-service connections` to list saved IDs. Both
native clients accept `--target ID --thread NATIVE_ID` to open a specific thread.

```sh
jet-service connections
jet --target "$TARGET_ID" \
  --thread "$THREAD_ID"
```

To disable a session, use its connection ID.

```sh
jet-service configure-connection \
  --connection "$TARGET_ID" \
  --registration disabled
```

Use `enabled` to reconnect. Detaching a shared local session revokes access
for its paired devices. Adding the same verified session again preserves
the original thread references.

## Pair a device

**Direct SSH** works without installing Jet on the remote host. For
**[automatic routing](../README.md#multiple-routes-to-one-host)**, pair with
the host's Jet service. Relays are optional.

1. On the tool's machine, sign in as its owner and add a **Local** session.
   Keep that account's `jet-service` running. Each account on the same host
   can share its own sessions.
2. Open **Sessions → Session settings** on the web or **Sessions → Access**
   on desktop. Add any Jet Server addresses in order of preference, save
   routes and select **Create pairing code**.
3. Transfer the code privately. On the other device choose **Add session → Pair**
   or **Ctrl+P → Pair a session** in the terminal. Enter a device name and
   an optional SSH alias for the host. Use a new code per device.
4. The session shows the route in use. Review paired devices or select
   **Revoke** from the owner's access settings to remove a device.

The single-use code expires after ten minutes. Only pair trusted devices.
They can read workspace files, send prompts and answer approvals for this
session. Pairing grants no shell access.

### Pair from a terminal

On `atlas`, run `jet-service connections`. Set `TARGET_ID` to the ID of the
local Codex session and replace the example addresses with your relays.
Repeat `--server` for each relay or omit it to keep the current list.

```sh
jet-service invite \
  --connection "$TARGET_ID" \
  --server https://a.example.org \
  --server https://b.example.org
```

On the laptop, use your SSH alias for `atlas` and paste the code at the
prompt. Omit `--ssh atlas` if you don't use SSH.

```sh
jet-service pair \
  --label Laptop --ssh atlas
jet-service connections
```

The last column of `jet-service connections` shows `local`, `ssh`, a relay
address or `offline`. If only the relays are reachable, Jet prefers the
first server you listed. When that server goes offline, the same session
ID appears with the second server's address.

### Change routes or revoke a device

Jet checks for a preferred route every eight seconds. If all routes go
offline, Jet keeps the session and drafts. If a send goes unconfirmed,
Jet checks the original receipt on the host.

Jet stores the session ID under `~/.local/state/jet/session-ids/` on the
tool's machine. Existing links and drafts keep their local IDs.

On the paired device, use its connection ID to replace the SSH and relay
settings. On the owner, omit `--ssh` to change which relays the host joins.

```sh
jet-service routes \
  --connection "$TARGET_ID" \
  --ssh atlas \
  --server https://b.example.org
```

Review devices on the host.

```sh
jet-service devices \
  --connection "$TARGET_ID"
```

Set `DEVICE_ID` to the ID of the device you want to revoke.

```sh
jet-service revoke \
  --connection "$TARGET_ID" \
  --device "$DEVICE_ID"
```

## Run a Jet Server

Run one relay process on a machine reachable by both the session host and
the client. Each host opens an outbound WebSocket. The relay keeps the
connections and pending replies in memory. It needs no coding tool or database.

```sh
uv run --project service --locked \
  jet-server --host 127.0.0.1 \
  --port 58427
```

Run the **[local health check](#local-addresses)** on the relay machine.
For remote clients, put an HTTPS reverse proxy in front of that port.
Forward WebSocket upgrades and POST requests to the same process, allow
request bodies up to 40 MiB and use a read timeout above 120 seconds.
Expose only the relay. The per-user `jet-service` stays private.

## Manage tools across sessions

Open **Tools** on desktop or web and choose **Add tool**. Define an MCP
server, import a `SKILL.md`, select a browser lane or review a plugin.
Choose the accounts and coding tools that should receive it. An unassigned
tool stays in the library. **Sync changes** publishes to changed profiles
over local or direct SSH connections. Jet also syncs on the next Jet turn.

Under **Tools → Sessions**, select an account to check its profile, set
credentials, check shared lane usage or **Discover tools** in the native
settings. Jet keeps its own files. Your existing Codex and OpenCode
settings and sessions stay in place. Start a new Codex thread to pick up
new tools. OpenCode connects MCP servers for the duration of a Jet turn.

See the **[tool guide](../service/src/jet/tools/README.md)** for host requirements,
credential storage, plugin manifests and the optional native CLI launcher.

## Work in a thread

### Send a follow-up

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

### Thread commands

Type `/` in the composer to see commands. Complete a command with Tab and
press Enter to run it. Remove any attachments before running a command.

| Command | Result |
| --- | --- |
| `/btw Why did this test fail?` | Ask a side question using the thread's context. The answer stays outside the main history, including during a turn. |
| `/fork` | Open a new native thread with the current conversation and model choices. The original remains available. |
| `/compact` | Ask the tool to summarize an idle thread to free context. |

The composer shows context usage reported by the tool. A token count
appears when the tool reports usage without a window size. Jet hides the
meter when the tool supplies neither.

### Review changes

Use **Review changes** on the web, **Changes** on desktop or `g` outside
the terminal editor to review the Git branch, changed files and staged and
unstaged diffs. Review is read-only and limited to the thread's workspace.
It requires Git on the host and Python 3 for direct SSH. Jet marks truncated
results and lists untracked files separately from the diffs.

### Terminal and browser

Open a conversation on desktop or web and use the terminal or globe button
in its header. Drag a divider to resize a pane.

- **Terminal** opens a real shell in the thread's working directory on a
  local or direct SSH session. Press **Ctrl + grave accent** to hide or show
  it without losing the shell. **End shell**, switching threads or losing the
  connection ends that terminal. Pairing a device grants no shell access.
- **Browser** opens beside the conversation. Enter a full address, such as
  the **[development server in the tour](#local-addresses)**. A localhost
  address points to the client machine. On desktop, press
  **Ctrl+L** in the browser to focus its address bar. Closing the browser
  clears its temporary WebKit session. Browser data stays separate from
  Jet's login and Chrome automation lanes. The web app uses an isolated
  frame. Use **Open address externally** if your browser or the site blocks
  the preview.

Desktop Tools and Terminal use the web assets served by Jet. If you built
`web/dist` after starting the service, restart it with the assets available.
For an installed service, run `systemctl --user restart jet.service` after
saving your work.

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

## Appearance

The **[status bar](../README.md#status-bars)** above the composer shows how
long the current turn has been running, even when you reopen a thread.
The trail moves while the tool works and pauses at **Needs input**.
Jet doesn't estimate a finish time.

Open **Preferences → Status theme** from the web sidebar or the desktop
inbox menu. In the CLI, press <kbd>Esc</kbd> then <kbd>,</kbd> and use the
arrow keys. Each client remembers its own choice. The CLI fits the artwork
into one line of text.

**Nyan Cat** is the default. Try **SpaceX Super Heavy** or **NASA Artemis**,
turn off **Animations** for a still illustration or choose **Text only**.
Other themes include Nyan Cat · Bar, Space shuttle, Fighter jet, Don Quixote,
Dolphin, Shark and Whale.

### Text size and zoom

**Text size** adjusts conversation and code text in the web and desktop apps.

Use **Zoom out**, **Reset zoom** and **Zoom in** beside the web and desktop theme
settings, or press Ctrl+-, Ctrl+0 and Ctrl++ (or Ctrl+=). The web app also accepts
the Command key. Each app remembers its own zoom from 50% to 200%. In the
terminal use your terminal emulator's font zoom.

## Development checks

Run the following checks from the repository root. The browser suite uses
Chromium at `/usr/bin/chromium` and removes its temporary build when the
test server closes.

```sh
uv run --project service --locked \
  pytest -q service/tests
uv run --project service --locked \
  ruff check service \
  scripts/install-local

cargo test --workspace --locked
cargo clippy --workspace \
  --all-targets --locked \
  -- -D warnings

npm --prefix web ci
npm --prefix web run typecheck
npm --prefix web run lint
npm --prefix web run build
npm --prefix web test
```
