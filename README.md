<h1 align="center">
  <img src="docs/media/jet.svg" alt="Jet · One workspace for Codex and OpenCode">
</h1>

<p align="center">
  <strong><a href="docs/media/jet-tour.mp4?raw=true">▶ Tour</a></strong> ·
  <a href="#run-locally">Install</a> ·
  <a href="#multiple-routes-to-one-host">Routes</a> ·
  <a href="#status-bars">Status&nbsp;bars</a>
</p>

**Jet** brings your local and remote **Codex** and **OpenCode** threads
together. Start a fix in the CLI, preview your app on the web and review
the diff on your Linux desktop. Switch clients or networks while the tool
keeps working on the same host.

<p align="center">
  <a href="docs/media/jet-tour.mp4?raw=true">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="docs/media/web.png">
      <img src="docs/media/jet-tour.webp" alt="Jet tour. Send a follow-up in the CLI, preview the Tokyo satellite pass in the web app and open the TypeScript source on desktop.">
    </picture>
  </a>
</p>

<p align="center">
  <strong><a href="docs/media/jet-tour.mp4?raw=true">Download MP4</a></strong> · 42 seconds · 3.4&nbsp;MiB
</p>

## One thread, three clients

Why is the satellite tracker a minute late? Follow **Tokyo flyover** on
`dev@atlas:Codex` as we test the 10° cutoff, preview the pass and inspect
the fix. Select a screenshot to see it at full size.

<table>
  <tr>
    <th width="33.33%">CLI<br>00:00</th>
    <th width="33.33%">Web<br>00:10</th>
    <th width="33.33%">Desktop<br>00:26</th>
  </tr>
  <tr>
    <td><a href="docs/media/cli.png"><img src="docs/media/cli.png" alt="Jet CLI showing the session list and a running test with Nyan Cat"></a></td>
    <td><a href="docs/media/web.png"><img src="docs/media/web.png" alt="Jet web app connected through a Jet Server, with the Orbit preview and SpaceX Super Heavy"></a></td>
    <td><a href="docs/media/desktop.png"><img src="docs/media/desktop.png" alt="Jet desktop app back on the local route with a TypeScript file open and NASA Artemis above the composer"></a></td>
  </tr>
</table>

*Recorded in Jet with a sample project and scripted tool replies.*

<a name="reach-one-session-over-several-connections"></a>

## Multiple routes to one host

A **session** is one tool running under one account on one machine.
Pair with `dev@atlas:Codex` once. Jet can reach its threads through any
of the four paths below.

![Four paths from Jet to one Codex session on atlas, in priority order. Localhost, SSH tunnel, Jet Server A, then Jet Server B.](docs/media/routes.svg)

Jet tries **localhost**, then **SSH** if configured, then your **Jet Servers**
in order. If you lose SSH when you leave home, a relay can take over.
When SSH becomes available again, Jet switches back. Codex keeps running
on `atlas` with the same history and approvals.

Run `jet-service connections` to see the active route for each session.
In the tour, the highlighted route changes from **Local** to **Jet Server**
at **00:16** and back to **Local** at **00:34**.

[Pair a device](docs/guide.md#pair-a-device) · [Try SSH with two relays](docs/guide.md#pair-from-a-terminal) · [Host a Jet Server](docs/guide.md#run-a-jet-server)

<a name="work-status-and-appearance"></a>

## Status bars

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/media/status-bars.png">
    <img src="docs/media/status-bars.webp" alt="Three Jet status bars. Nyan Cat trails a rainbow, SpaceX Super Heavy leaves a gold plume and NASA Artemis flies through a field of stars.">
  </picture>
</p>

Keep **Nyan Cat** in the CLI, launch **SpaceX Super Heavy** on the web
and fly **NASA Artemis** on desktop. Each client remembers its own theme.
The timer above the composer shows elapsed time, even when you reopen a
thread. The animation pauses at **Needs input**.

- **Web and desktop** — Open **Preferences → Status theme**.
- **CLI** — Press <kbd>Esc</kbd> then <kbd>,</kbd> and use the arrow keys.

Turn off **Animations** for a still illustration or choose **Text only**.

## Run locally

On **Linux** with systemd, install uv, Node.js 26 and stable Rust.
The desktop app also needs development headers for GTK 4.10+,
libadwaita 1.4+ and WebKitGTK 6.0. Run these commands from the repository
root as your regular user.

```sh
scripts/install-local --start
~/.local/bin/jet-service login-url
```

Open the one-time link for the **web app**, run `~/.local/bin/jet` for the
**CLI** or launch **Jet** from the **desktop** menu. All three use the
same per-user service. Keep the checkout in place.

For CLI and web only, add `--without-desktop` to the installer command.

[Installation guide](docs/guide.md#install-for-your-account) · [Run without installing](docs/guide.md#run-a-build-directly) · [Upgrade from Air Command](docs/guide.md#upgrade-from-air-command)

### Connect a coding tool

Start the tool on the machine where your project lives.

- **Codex** — Sign in and run `codex app-server daemon start`.
- **OpenCode 2.x** — Run `opencode service start`. Jet will ask for its
  loopback port and a private password file on the Jet machine.

Choose **Add session → Local** or **SSH** on web or desktop. In the CLI,
press <kbd>Ctrl</kbd>+<kbd>P</kbd> and choose **Add local session** or
**Add SSH session**. Select the tool, verify the connection and open a
thread. Jet also lists threads you started in the coding tool itself.

For a remote host, **[set up OpenSSH](docs/guide.md#connect-a-coding-tool)**
first. Direct SSH works without installing Jet on the host. Pair with
the host's Jet service for automatic route switching.

## Work in a thread

Send a **[follow-up](docs/guide.md#send-a-follow-up)** with
<kbd>Ctrl</kbd>+<kbd>S</kbd> in the CLI or <kbd>Ctrl</kbd>+<kbd>Enter</kbd>
on web and desktop. Type `/` in the composer for more options.

| Command | What happens |
| --- | --- |
| `/btw Why 10 degrees?` | Ask a side question without adding it to the main history. |
| `/fork` | Start a new thread with the same conversation and model choices. |
| `/compact` | Summarize an idle thread to free up context. |

Open **Changes** on desktop or web to review staged and unstaged diffs.
In the CLI, press <kbd>Esc</kbd> then <kbd>g</kbd>. Select a filename in
a reply or the list of changes to **[preview the file](docs/guide.md#file-previews)**
from the thread's workspace.

### Terminal and browser

On web and desktop, use the globe in the thread header to preview a site
beside the conversation. In the tour, the tracker runs on the client
while Codex works on `atlas`.

The **[integrated terminal](docs/guide.md#terminal-and-browser)** opens a
shell in the project's working directory on local and direct SSH sessions.
Pairing alone grants no shell access.

### Manage tools across sessions

Open **Tools** on desktop or web. Assign an MCP server, skill, browser
lane or plugin to selected sessions. **Sync changes** updates the assigned
profiles over local or direct SSH connections. Your existing Codex and
OpenCode settings stay in place.

[Manage assignments](docs/guide.md#manage-tools-across-sessions) · [Jet Tools reference](service/src/jet/tools/README.md)

## Develop

Jet's per-user service handles the coding tool protocols and tells all
three clients which features each tool supports.

[Jet guide](docs/guide.md) · [Build from source](docs/guide.md#run-a-build-directly) · [Run the checks](docs/guide.md#development-checks) · [Add a connector](service/src/jet/connectors/README.md) · [MIT license](LICENSE)
