# Air Command cutover

This historical record uses the product and installation names at cutover.
The product is now Jet; see `README.md` for current commands and upgrade steps.

The extraction started with Wingman `eb5a854`. Air Command owns the browser,
GTK desktop, terminal client, and per-user connection service. Wingman
`b4f01c3` removes the embedded clients and their packaging. Existing cluster
conversations continue to use Hangar, with Formation and File Store available
when those endpoints are configured.

## Installed setup

- The user service is `air-command.service`. The browser serves on
  http://127.0.0.1:58426. The old browser origin at http://127.0.0.1:58425
  serves the same Air Command build so users can import tab-scoped drafts.
  Both listeners bind to loopback. Use SSH forwarding for browser access
  from another machine.
- The installed native entry points are `air-command` and
  `air-command-desktop`. The app menu opens the independent desktop entry.
  The saved sources include the local Wingman cluster, Codex on Endurance and
  Endeavour, and OpenCode on Endeavour.
- The old Coding web instance is inactive and disabled. Its drop-in,
  launcher, and removal configuration are backed up in
  `/srv/build/air-command-cutover/rollback/` on the installation host.
  Hangar, Formation, and File Store kept their original service process IDs
  through the switch.

## Verification

| Check | Observed result |
| --- | --- |
| Independent source build | A source archive outside the Wingman workspace built the terminal without GTK, installed the Python service, and built the web assets. The standalone service started from empty XDG profile directories with the Wingman integration disabled. |
| Independent remote work | Codex and OpenCode 2.5.0 accepted real SSH threads and prompts. Both read an attachment, returned its contents, and exposed the stored command output on reopen. Disabling and enabling either source kept its saved ID. |
| Shared native and web Inbox | The installed terminal reopened a provider-specific thread on each tool. The installed desktop opened the specified OpenCode session in a private Wayland session and saved its exact selection. Chromium reopened both histories and showed Wingman, Codex and OpenCode in New thread at the previous browser origin. |
| Cluster integration | Air Command opened stored cluster history and created a real cluster Codex thread through the native API. Repeating its creation key returned the same thread. Regression fixtures cover direct work, pending decisions, prepared operations, project/task actions, file uploads, and partial Formation configuration. |
| Browser migration | Tests cover old links, imported browser settings and drafts, export/import, independent drafts for identical native IDs, target-scoped attachments, and source-specific startup selection. Import submits no remote commands. |
| OpenCode forms | The exact-session answer path passed fixture tests and accepted a typed response on a disposable OpenCode 2.5.0 service on Endurance. The native request panels use the same answer action. The OpenCode API defines form discovery and replies at https://opencode.ai/docs/build/api. |
| Automated checks | Air Command passed 31 Rust unit tests, 27 Python tests, and 14 browser tests, along with Rust formatting and Clippy, Ruff, TypeScript and ESLint. Wingman passed its Rust checks, the remaining admin frontend builds, and fresh unit generation in isolated configuration. |
| Baseline failures | The Wingman backend suite reported 388 passes and 23 skips. The TLS test passed when rerun with the project virtual environment on PATH. The Formation upgrade fixture still expects migration 0047 as the last migration and fails identically at the original Wingman revision, which already includes 0048. A Formation frontend scale test passed in a sequential rerun. |

The live checks exercised provider history, sends, attachments, reconnecting
sources, typed forms, and cluster creation. Race cases for approvals and lost
responses ran as fixtures. The full desktop input and latency matrix remains
unmeasured.

After the successful Endeavour OpenCode tests, its background service stopped
responding even to HTTP requests originating on Endeavour. Its process was
blocked in kernel I/O, with sustained system-wide I/O pressure. The saved
connections remain available for reconnecting once their providers respond.
The final installed smoke check opened the Wingman and Endurance Codex
directories. Both Endeavour targets failed to respond successfully during
that check. The disposable OpenCode service on Endurance passed the final
form protocol check.

OpenCode interrupt is session-scoped on the tested API. Air Command leaves
turn-targeted interrupt and steer unavailable for OpenCode. OpenCode's
**Hide thread in Air Command** changes visibility in Air Command. Codex
archive and restore use the provider's archive API.

## Recovery

Launch the browser using `air-command-service login-url`. Import a native
Wingman profile with `air-command-service import-wingman --preview` followed
by `air-command-service import-wingman`. Open **Preferences** at the prior
origin to import or export browser drafts. A cluster must match the verified
legacy endpoint for those drafts to be assigned to it.

For a service rollback on the installation host, stop Air Command before
restoring the preserved Wingman Coding web registration and launcher. The
two services need exclusive ownership of port 58425. Reconcile unsettled
commands with their original providers before resubmitting. Cluster and SSH
histories remain with their owners.
