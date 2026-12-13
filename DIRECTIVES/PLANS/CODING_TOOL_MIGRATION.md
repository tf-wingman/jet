# Move Wingman Coding into Air Command

**Scope** — Migration plan for the web, Linux desktop and terminal clients. Source review at Wingman `eb5a854c6fc4cce8d4030ec1d372b276e9833db1`. Air Command starts at `a3e4961` with its own Git history and MIT license.

## What the user can do

Install Air Command on a machine with an SSH client. Add a remote host running Codex, OpenCode or both. Create a thread in a directory on that host, discover existing sessions, continue one, switch machines and come back to the same draft and reading position. The first run and the entire SSH workflow must work with Wingman absent.

A Wingman cluster is another saved connection. Its threads can appear alongside independent sessions in the same Inbox. A single machine can appear through both routes. Choosing a thread always chooses its original execution authority.

| New thread choice | What the user chooses next | Where work runs and history lives |
| --- | --- | --- |
| Wingman cluster | Saved cluster, member node, workspace, compatible template and tool/profile, model and effort | Hangar routes the turn to the owner. The cluster stores its Conversation. |
| Codex over SSH | SSH host, Codex runtime, remote directory, title and supported model/effort | The remote user's Codex app-server and native thread store |
| OpenCode over SSH | SSH host, OpenCode service, remote directory, title and supported agent/model options | The selected remote OpenCode service and native session store |

Example on one workstation with a cluster and two independent hosts. The labels below are illustrative.

```text
New thread
  Wingman     Team cluster   → choose a member node
  Codex       build-box      → choose a remote directory
  OpenCode    build-box      → choose a remote directory
  Codex       laptop         → choose a remote directory
  + Add connection

Threads                                        Source
  Review login      accounts · build-box        Team cluster / Codex
  Review login      accounts · build-box        SSH / Codex
  Review login      accounts · build-box        SSH / OpenCode
  Review login      accounts · laptop           SSH / Codex
```

### Connections and thread management

- **Add connection** is available from first run, Preferences and New thread on every surface. For a cluster, accept a Hangar API base and trust settings, plus optional Formation and File Store endpoints. For SSH, add an OpenSSH alias once, probe both tools and enable either or both. Allow another account, runtime profile or service endpoint on the same machine. Show the verified host, user, tool version, authentication state and capabilities before saving.
- **New thread** starts with the destination. Cluster creation loads choices only for that cluster. Direct creation accepts a remote working directory and the tool's own settings. Validate the directory on that machine, show the resolved location and reject mismatches. On destination changes discard incompatible choices, invalidate outstanding lookups and retain the unsent title and text. Never transfer an uploaded attachment implicitly.
- **Threads** offers All and per-connection views, search by title, workspace, host and tool, paging, drafts, waiting decisions, open and historical work. Label every row and the active composer with enough source information to distinguish duplicates. Preserve each source's ordering and cursor, group by connection in All, and let slow sources load independently. Show partial results and per-source retry. An offline host must never empty another host's list.
- **Open existing** lists native sessions through the selected account. Opening history is a read. Resume only on explicit continuation when the runtime can confirm the exact session and workspace. A separately running terminal can own work the connected server cannot control. Show the available history and explain the control limitation. Never create a replacement session behind the same row.
- **Manage** exposes reconnect, inspect source, refresh, model settings, and supported rename, archive and restore actions. Distinguish local hiding, provider archiving and a cluster instance ending. Require a provider-supported operation for a remote change. Removing a saved connection detaches it locally. Keep recoverable pending operations and drafts scoped to the retired identity. Show affected work before disconnecting. A viewer closing or switching threads must leave running work alone.
- **Startup** resolves an explicit link or CLI selection, then the last valid open thread in scope, then an open entry, then New thread. An explicit unavailable selection stays visible with recovery actions. Preserve Back, refresh, off-page selections, keyboard focus, scroll anchors, pending decisions, and all six themes.

## Source map and ownership

Paths in the first column are relative to the reviewed Wingman checkout. The extraction covers **53 tracked app files** before shared dependencies. Use Git's tracked file list at the selected revision, including tests, fonts and notices. Exclude build output, local configuration, caches, credentials and runtime data.

| Current source | Move or adapt in Air Command | Wingman after cutover |
| --- | --- | --- |
| `frontend/apps/coding/` (30) | Move React, CSS, Vite, Inter and its OFL notice, four Playwright suites and web entry to `web/`. Replace the service shell, endpoint setup and API hooks. | Remove the app workspace and regenerate the npm lockfile. |
| `cli/apps/coding/` (10) | Move Ratatui/Crossterm, Markdown, timeline, session, input and tests to `apps/terminal/`. Replace connection, creation, directory and live calls. | Retire `wingman-coding` from the Cargo workspace. |
| `cli/apps/coding-desktop/` (13) | Move GTK4/libadwaita, native controls, theme and launcher to `apps/desktop/`. Keep GTK dependencies exclusive to desktop. | Retire `wingman-coding-desktop` and its desktop entry. |
| `cli/crates/wingman-client/src/{coding.rs,coding/,formation.rs}` | Extract rendering helpers and tests. Move Hangar wire types, settings, catalog, command receipts, SSE decoding, uploads and Formation operations into the optional integration. | Check remaining callers, then remove Coding-only modules, exports and dependencies together. `formation.rs` here serves Coding and imports `coding::Attachment`. |
| `cli/crates/wingman-client/src/{api.rs,profile.rs}` and `cli/crates/wingman-terminal/src/` | Adapt only required HTTP, TLS and profile logic in the cluster adapter. Bring over terminal lifecycle, text/input, forms, reader, pointer targets and palette code with their tests. Share palette data with GTK. | Keep the shared crates. The three admin apps use API and profile re-exports through `wingman-terminal`. |
| `frontend/packages/ui/`, `frontend/{package.json,tsconfig.json,eslint.config.js}` | Extract the dialog, notices, copy/format helpers, theme and CSS tokens actually used. Declare React, React DOM, router, icons, fonts and query dependencies explicitly. Own Vite base path, TypeScript, lint, tests and lockfile. | Keep the admin UI package and shared Vite setup for remaining apps. |
| `scripts/setup-local`, `backend/config/examples/*.toml`, root, CLI and frontend READMEs | Supply independent installation, web serving and release instructions. Replace launcher identity, config names and CLI help. | Remove Coding web registration, generated config branch, unit dependency and obsolete example origins after migration. |
| `backend/services/hangar/src/hangar/{agent_registry,agent_harness,conversation,coding_agent_connector}/`, Formation, File Store and `backend/db/` | Consume the published service protocols through the cluster integration. Use connector behavior and tests as references for direct adapters. | Retain the service APIs, owner routing, provider processes, Conversation, dispatch, file storage, migrations, grants and backend tests. They also serve managed agents. |

The original UX baselines are `DIRECTIVES/PLANS/CODING_CLIENTS_LAYOUT.md`, `DIRECTIVES/PLANS/CODING_CLIENTS_UX.md` and `DIRECTIVES/AUDITS/CODING_CLIENTS_ACCEPTANCE.md` in Wingman. Carry the applicable behavior and sanitized fixtures into Air Command. Keep historical audit records with their source revision. Update active Wingman plan indexes and specifications to describe the external client contract.

### Coupling that a directory move would miss

1. Web `main.tsx` gates the entire app on `ServiceProvider service="hangar"`, fetches `instances`, and routes `/:instanceId`. `new-thread.tsx` requires the built-in Direct group and catalog. `draft-ids.ts` discards IDs outside a UUID-shaped pattern. `thread.tsx`, `model-settings.tsx`, `turn-controls.tsx`, `live.ts` and `work-evidence.tsx` construct service paths or interpret receipts directly.
2. Terminal `main.rs` resolves three Wingman services and gates work on `coding_turns`. `session.rs` accepts UUIDs and hashes the endpoint identity into a selection filename. `direct.rs`, `live.rs` and `managed.rs` bind actions to a single service client. GTK `app.rs` has another `Instance` type, a UUID argument and its own Hangar connection. `app/inbox.rs`, `app/creation.rs`, `app/settings.rs` and `app/coding/{live,managed}.rs` repeat parts of those assumptions.
3. Web `transcript.tsx` and Rust `coding/transcript.rs` recognize a Commander prompt and parse old prepared text beginning with `Wingman agent:`. Move that compatibility logic into the cluster adapter. Native prompts containing the same literal text must render verbatim. Keep original input, prepared input, command output, failures and file diffs distinct.
4. The shared Vite plugin reads `backend/config/local/web`. Native profiles default to `wingman/clients.toml`. Setup generates `wingman-web@coding.service` on port `58425` under `wingman.target`. A standalone build needs its own startup, trust, preferences and packaging paths.

## Proposed architecture

Use one small **per-user Air Command process** on the computer controlling the connections. Start it on demand from the native clients or run it as a user service for the web app. This lets the browser use SSH without handling private keys and lets the three clients share live sessions, pending decisions and command recovery. The process owns client connections. Execution and authoritative history stay on the selected backend.

```text
React web ── same-origin HTTP + events ───┐
GTK desktop ── private local socket ──────┼─ Air Command
Terminal ───── private local socket ──────┘    ├─ Codex adapter ───── SSH → app-server
                                              ├─ OpenCode adapter ── SSH → OpenCode service
                                              └─ Wingman adapter ─── API → cluster
```

- Put the neutral contract and Rust client in `crates/client/`, connection management and adapter dispatch in `apps/service/`, and provider implementations in `integrations/{codex,opencode,wingman}/`. Place reusable presentation code under `crates/`. Keep one Cargo workspace and a separately buildable `web/`. Share the transport contract with TypeScript through generated types or checked wire fixtures. Use one implementation of each remote protocol.
- Ship the cluster integration as an optional module with the official builds. Its registration supplies the connection choice and its own creation and managed-work panels. Load the matching view by integration ID only when the service advertises it. Keep service names, endpoint conventions, legacy imports, role rules and managed action payloads inside that integration and its surface-specific views. A build excluding it must compile and run the full SSH path. Avoid a general plugin framework.
- Bind the native socket under the user's private runtime directory. Serve browser assets and API together on authenticated loopback by default. Check host, origin, session and write authorization, including event subscriptions. Offer browser access from another machine via SSH forwarding to this listener. In that case the service host supplies the SSH identity and aliases. Authorize browser sessions using a single-use local login and an HTTP-only session cookie. Keep native access restricted to the OS user. Keep access to connection setup under the same user boundary. Restrict exposed operations to the typed client API.
- Reuse installed OpenSSH, the user's SSH configuration, host verification, agent and jump host support. Probe using fixed commands without a PTY. Pass workspaces and prompts as structured protocol data. Validate aliases, executable overrides and ports. Surface unknown or changed host keys, authentication failures, missing executables, tool sign-in and incompatible versions separately. Give each connection a timeout, bounded retry and independent stream. Clean up owned tunnels on disconnect.
- Store Air Command profiles under `$XDG_CONFIG_HOME/air-command/` and selections, mappings and unresolved operations under `$XDG_STATE_HOME/air-command/`, with standard XDG fallbacks. Use a single writer, private permissions and atomic updates. Store credential references in profiles and secrets in the user's credential store. Keep SSH keys and model credentials with their original owners. Local state is a recoverable index and command journal. A fresh install can repopulate thread history from its sources without a Wingman checkout, database or service.

### Thread identity and commands

| Object | Contract |
| --- | --- |
| Connection | Stable local ID, display label, transport settings, verified remote identity, availability, supported tools. A rename preserves identity. A different account, host identity or cluster requires a new binding. |
| Target | Stable ID for one cluster or one SSH host/account/tool/runtime profile. Two tools on one SSH alias produce two targets. Associate alternate endpoints for the same verified authority with one target. |
| Thread | `(target_id, native_id)` where the native ID is opaque. Use the Hangar instance ID, Codex thread ID or OpenCode session ID. Keep workspace, owning node, model, lifecycle and activity as metadata. Preserve backend-specific references inside the adapter. |
| Turn and decision | Scope each to the thread, exact native turn or execution, and provider request ID. Include connection generation for transient request IDs. Distinguish active, waiting, interrupted, failed, finished, offline and uncertain outcomes. |
| Operation | Client-generated command ID, immutable target, input fingerprint, state, provider references and result. Deduplicate retries for the same operation. Reject changed input under the same ID. |

Use the complete thread key in query caches, draft maps, bookmarks, attachment handles, pending commands, listeners, selection files and links. Encode opaque IDs in a reversible route-safe format. Proposed web route `/threads/<target>/<encoded-id>` and native flags `--target <target> --thread <id>`. Reject ambiguous unqualified IDs. Routes carrying an unknown target open connection recovery. Never resolve them by matching a title, working directory, or the currently selected host.

Expose these operations through the same versioned local API on both transports.

| Area | Operations and response |
| --- | --- |
| Connections | List, add, probe, reconnect, disable, forget. Return verified identity and capabilities per target. |
| Directory | List targets, available creation options, workspaces and models. Page threads by target, filter and lifecycle. Read one by ID independently of the current page. Create with a stable operation ID. |
| Conversation | Read paged messages, current snapshot, active turn, pending requests, available actions and bounded work details. Subscribe to changes. Use stable entry IDs for live-to-final replacement and scroll restoration. |
| Commands | Send input, resolve an operation, answer, steer, interrupt, change settings and apply supported lifecycle operations. Recheck current capability and target at execution. Return an explicit rejection, receipt or uncertainty. |
| Files and optional views | Stage supported inputs on the selected target. Return typed handles with scope and lifetime. Let the integration supply links, details and operations specific to that service. |

**Recovery.** Record intent before dispatch. Serialize competing writes to the same thread or decision in the local process. The remote authority decides conflicts with other clients. Never assume a local lock covers a second workstation or a native terminal. After a lost response, reconcile against provider IDs and history before retrying. Permit automatic replay only when the remote operation has a documented safe replay key. Otherwise retain the original draft, mark the result uncertain and offer inspection. A successful submission and a completed turn are different states.

**Events.** Subscribe, take a fresh snapshot, merge buffered updates by identity and discard stale connection generations. Refresh history and outstanding decisions after gaps or overflow. Reconcile transient text against the committed message once. Detaching a UI only removes its subscription. On service restart or SSH loss check the remote state before claiming that work finished, vanished or can resume. Never replay a stale approval or interrupt.

## Adapter implementation

For SSH targets, check the selected remote account, executable version and service availability separately. If an installed service is stopped, offer **Start on this host** using the supported `codex app-server daemon start` or `opencode service start` command, then repeat the probe. If a tool needs sign-in, direct the user to that tool on the selected host. A connection test should never submit a model prompt or modify an existing session. Air Command needs no custom agent installed on the remote node.

### Wingman cluster

1. Use one configured Hangar API base per cluster with optional verified alternatives. Check `/meta`, API major, service kind, cluster identity, CA and capabilities. Support SSH forwarding for a private API while preserving the configured TLS name and path prefix. Keep the documented local development HTTP exception explicit and loopback-only. Validate optional Formation and File Store endpoints independently. Use public web bases only for links.
2. Translate `GET /instances?lifecycle=open|ended`, individual instance reads, `/nodes`, `/groups`, `/templates`, `/harnesses` and `/coding-tools?node_id=…`. Create through `POST /instances` with Commander attribution, compatible Direct group, template and harness, idempotency key and workspace. Preserve both created and provisioning responses. Honor `If-Match` on settings. Use the instance's Conversation ID to page `/conversations/{id}/entries`.
3. Map `/instances/{id}/coding` actions, `/events` snapshots, `/turns`, receipt lookup, work reports, steering, interrupts and exact request answers. Keep Hangar's key reuse, owner routing, stale-command checks, prompt preparation and reply destination. Recover the committed result by output entry ID. A cluster-managed Codex or OpenCode session always goes through this route. Keep any other cluster-advertised tool, including Claude Code, accessible through the same integration.
4. Preserve role-specific behavior in integration views. Show project launch and delegation receipts independently. Retain Project Manager requests, Drone Task comments, question entry IDs, stop/resume and interruption IDs. Task answers and runtime approvals have different destinations. Keep File Store SHA-256 uploads and filename references scoped to that cluster. Degrade only the dependent controls when a secondary service is unavailable.
5. **Prevent duplicate control.** `agent_registry/instances.py` exposes `thread_ref`, connector and node even though the current client models discard the reference. For mapped host/account/runtime identities index known bindings across open and ended pages. Suppress direct continuation of matching sessions and link to the cluster row. Persist known ownership through outages. Use a separate runtime profile or OS account for independent work on a shared host when ownership is ambiguous. Keep ambiguous sessions read-only until verified. A standalone client cannot infer ownership by an unknown cluster from a native title. Direct profiles must work without querying for a cluster.

### Codex over SSH

- Prefer the user's running Codex app-server daemon. With a compatible CLI, open `ssh -T <alias> codex app-server proxy`. The proxy relays raw socket bytes. Perform the Unix control socket's WebSocket upgrade through that stream, then exchange JSON-RPC. A plain `codex app-server --stdio` subprocess uses newline-delimited JSON and owns a different process lifetime. Offer that mode explicitly where needed and qualify its reconnect limits separately. Avoid silently starting a second server after a failure. https://learn.chatgpt.com/docs/app-server
- Negotiate `initialize` and `initialized`, check account state and `model/list`. Page `thread/list` with explicit source filters including `appServer` alongside interactive sources. Reconcile known IDs directly. Read metadata with `thread/read` and page history with `thread/turns/list` and supported item reads. Check archived and loaded states separately. Start a persistent thread with remote `cwd`, save the returned ID and name it when supported. For an existing thread verify identity and path around `thread/resume`.
- Send `turn/start` with a stable `clientUserMessageId`. On lost acknowledgement look for the matching user item in stored turns, as in Hangar's `codex.py::observe_dispatch`. Treat that ID as correlation evidence. Multiple matches or a missing match leave uncertainty. Map item deltas, command/file evidence, approval requests, resolution and final status. Use `expectedTurnId` for steer and `turnId` for interrupt. Expire connection-local approval handles on disconnect and obtain fresh evidence before re-enabling them.
- Review evidence includes the installed Codex CLI `0.177.3` generated schema and a bidirectional raw relay check against a disposable Unix socket. The daemon handshake, multi-client behavior and reconnect during a real remote turn still require live qualification.

### OpenCode over SSH

- Connect to the selected user's existing background service. Discover the address with `opencode service status` or accept its configured loopback port. Forward it over SSH to a private local endpoint. Authenticate the HTTP client using the service's supported credentials, verify `GET /api/info` and check the API version. Keep generated passwords and pairing data out of URLs in logs and saved profiles. Use the existing service to see its live sessions. https://opencode.ai/docs/cli/web/
- Target the v2 API. Page `GET /api/session`, fetch individual sessions and messages, inspect pending inbox items and load `/api/model`. Create through `POST /api/session` with a provider-valid ID and explicit remote `location`. Verify the returned location and ID. Submit through `POST /api/session/{id}/prompt` with a stable provider-valid message ID. The current schema defines replay for both IDs. Test support against the deployed version before enabling retries. A prompt receipt means queued. https://opencode.ai/docs/openapi.json
- Subscribe to `/api/event`, filter by the exact session and location, then reconcile session state, inbox, messages, permissions and forms on reconnect. The stream can drop events. Keep permission replies and form answers tied to their individual request IDs. Treat session-level interrupt separately from turn-targeted control. Never forward a delayed turn interrupt as a session-wide stop. Offer steering only where delivery and targeting have been verified. https://opencode.ai/docs/build/api
- Local CLI help confirms OpenCode `2.5.0` exposes the service and API commands. Verify the installed server against the published experimental API using fixtures and a real SSH host. Hangar's `opencode.py` launches `opencode acp` and relies on Hangar for the directory and Conversation. Reuse its behavior tests for permission handling and work evidence. Direct discovery and history must come from the selected service.

For both direct adapters, preserve native author roles, content, timestamps, tool failures and available diffs. Pass only supported native attachment types. Where a remote path is required, stage the selected file with SFTP in a private per-operation directory, verify size and digest, and retain it until the provider has consumed it. Clean up only Air Command's own temporary files. Show unsupported operations and partial failures accurately. Direct prompts carry the user's text and the selected runtime's native settings.

## Delivery order and exit checks

Implement the split in the order below. Keep commits local to the repository that owns each change. Keep the existing installation available until cutover. Record source revision, remote tool versions and actual test outcomes with the release.

| Step | Work | Exit check |
| --- | --- | --- |
| 1. Freeze the client baseline | Refresh the source inventory, record the exact import commit and run the existing client suites. Capture redacted cluster contracts for creation, paging, history, live work, approvals, settings, attachments and managed commands. | Reproduce the existing workflows and document any pre-existing failures. Keep the original 12 Playwright cases across `fleet`, `direct`, `live` and `managed` as regression coverage. |
| 2. Prove remote access | From the intended service host, use a disposable remote workspace and authenticated test accounts to connect to an existing Codex daemon and OpenCode service. Exercise enumeration, create, reopen, send, approval, loss of SSH and recovery. | Record a capability matrix per installed version. Confirm each session is visible in its native tool and identify which actions remain available after disconnect. |
| 3. Establish the independent build | Import the tracked clients with provenance and required shared code, adapt manifests and names, own both lockfiles and bring over tests. Define the local contract and a fixture adapter. | A clean checkout builds without sibling paths or Wingman packages. All three surfaces open an empty Inbox, add a fixture connection, switch duplicate IDs, render history and keep drafts isolated. |
| 4. Complete one vertical slice | Implement the local process, connection storage, SSH transport and Codex adapter. Replace startup, New thread, directory, composer, history, live controls and settings in each client. | With only an SSH alias, create in web, observe in GTK, answer in the terminal, reopen in Codex and reconcile one final message. Close every viewer mid-turn and reconnect. |
| 5. Add OpenCode and mixed hosts | Implement OpenCode discovery, service authentication, location mapping, paging, queue, events, decisions and recovery. Exercise both tools on one alias and the same tool on a second host. | Create and resume independent sessions through all three clients. Take one host offline, continue on the other and verify the original thread resumes with its draft. |
| 6. Restore cluster parity | Put the cluster protocol, legacy transcript translation, creation fields, project/task views and attachment handling behind the optional integration. Add cluster and SSH connections to the same profile. | Complete existing direct and managed journeys across two cluster nodes. Test a matching native binding, offline owner, partial service loss, approval race and lost receipt. Repeat SSH tests with the integration excluded. |
| 7. Package and migrate | Publish independent terminal, desktop and web install paths, service startup and profile import. Stage alongside the old installation on a separate port. Recheck source changes since step 1. | Verify fresh install, upgrade, restart, independent uninstall and rollback with real saved state. Terminal installation works on a host without GTK. |
| 8. Retire the embedded clients | After the independent release passes, make focused Wingman removal commits covering apps, unused Coding client modules, workspace dependencies, setup, examples, docs and active plans. | Clean Wingman installs provide the three service apps and their admin clients. Air Command runs independently and can still open existing cluster work through the public APIs. |

### Migrate existing users

- Offer an explicit, repeatable **Import Wingman connections** action. Read the selected `clients.toml` profile, CA references, terminal `clients.coding-terminal.toml`, hashed last-thread selections, `coding-desktop-theme` and `coding-desktop-thread-<deployment>`. Resolve custom paths using the old loaders' rules. Preview imported endpoints, verify cluster and deployment identity, and map old IDs to the new target. Preserve existing Air Command edits and leave the source files available for rollback.
- Provide a browser export from the old origin while the original tab is open. Include the selected endpoint, theme, rail, last thread, drafts, pending creation, sends, controls and Formation operation keys. Inspect both local storage and tab-scoped session storage. Offer same-origin import when available. For an origin change, require an explicit local export/import and identify records that cannot be mapped. Keep exports private. Save or copy unsent in-memory native drafts before closing the old processes.
- Match legacy `/<instance-uuid>` links and `--thread UUID` only to the verified cluster. Prompt for the cluster if ambiguous. Keep the original operation keys and payloads for pending writes and resolve receipts before offering resubmission. Never replay imported commands on startup. Existing cluster histories stay in place and remain visible through that connection.
- Install `air-command`, `air-command-desktop`, a matching desktop entry and an independently managed service with the built web assets. Replace old startup names, `WINGMAN_*` environment lookups, browser globals, package scopes, desktop application ID and preference namespaces. Keep legacy key handling inside the importer. Preserve web base paths, private CA support and accessible theme choices.
- During cutover stop only the old Coding web unit, remove its generated dependency from the user target and retire superseded launchers after verification. Regenerating the target alone can leave a stale unit on disk. Review existing user-managed origins separately from tracked examples. Use the old web address only after the port is free. Avoid restarting agent services during the client switch.

**Rollback.** Keep the previous binaries, web build, unit definition, profile files and source revision available through qualification. On failure, stop the new listener, restore the old Coding launcher and web unit, and reconcile outstanding operations with their original backend before sending again. Independent sessions remain accessible through their native clients. Revert only the relevant removal commits if source restoration is needed.

## Release verification

| Failure or boundary | Evidence required |
| --- | --- |
| Standalone installation | Fresh user, no Wingman checkout, settings, environment variables, PostgreSQL or services. Launch all clients and complete real turns on remote Codex and OpenCode. Inspect outbound connections and dependency graphs. Disabling every cluster must leave SSH fully functional. |
| Thread isolation | Two hosts, one host with both tools, two profiles for the same tool, duplicate titles and identical synthetic native IDs. Include non-UUID IDs and delayed old responses. Verify correct target for drafts, files, search, approval, settings, events, notifications, links, history and last selection. |
| Managed ownership | Show the same real native session through SSH and a mapped cluster. Drop cluster access with SSH still healthy. Attempt continuation through search, deep link and a stale composer. Only the original cluster route can operate the managed session. |
| Lost writes and races | Drop acknowledgement after creation and send. Restart the local process mid-write. Race two answers, close a decision externally and issue a stale interrupt after the next turn starts. Confirm one remote effect or an explicit unresolved outcome. |
| Protocol gaps | Disconnect mid-stream, overflow a consumer, expire a page cursor, change a host key, revoke auth and swap the endpoint to a different account. Recover a fresh snapshot or show the specific blocker without redirecting the command. |
| Cluster workflows | Verify direct work, prepared input, work evidence, coordinator project receipt with failed delegation, PM request, Drone handoff and exact Task question, explicit resume, File Store integrity, actor attribution and reply isolation from chat. |
| Client parity | Test installed GTK and web at 1440×900 and narrow widths, terminal at 80×24 and 144×37, keyboard, paste, mouse, tmux, theme preview and clean exit. Test six themes, path-prefixed web links, old history and a long scrolled reply. Retain the terminal workload target of p95 local input-to-paint below 50 ms with 10,000 records and 500 ms simulated latency. |
| Repository split | Run dependency and string checks on production code, manifests, lockfiles, scripts and launchers. Allow Wingman references only in the optional integration, its compatibility views, tests, required attribution and documentation. Verify clean builds of both repositories in isolation. |

### Check commands

Run the baseline in Wingman's `cli/` with `cargo test --workspace --locked`, `cargo fmt --all -- --check` and `cargo clippy --workspace --all-targets --locked -- -D warnings`. In `frontend/` run `npm ci`, `npm run typecheck`, `npm run lint`, `npm run build --workspace @wingman/coding-web` and `npx playwright test --config=apps/coding/playwright.config.ts`. The top-level frontend test script currently skips Coding.

Give Air Command equivalent Cargo checks at its root and `npm ci`, `npm run typecheck`, `npm run lint`, `npm run build` and `npm test` in `web/`. Include builds with and without the optional cluster module. Run the live SSH and mixed-source scenarios separately from fixtures. Record observed versions and sanitized results.

After removal, rerun the Wingman workspace checks, the complete remaining frontend build and `npm test`, plus the Hangar and Formation suites from `backend/` using `uv run pytest services/hangar/tests services/formation/tests` in an isolated test environment. Exercise a fresh setup and an upgrade with an existing generated web unit. Check that the admin clients still resolve profiles and that the external cluster adapter can read and continue a pre-migration thread.
