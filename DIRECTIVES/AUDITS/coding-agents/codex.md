# Codex

**The most useful design for Jet is the separation of conversation identity, live execution and client attachment.** A user can read a thread through one process while another process still controls the work.

Reviewed 25 December 2026. Source references below start in `alts/codex/codex/codex-rs/` unless another repository is named. This is a static review of upstream `f8cc658d4616`. Individual features can depend on version, platform or rollout.

## What is public

The `openai/codex` repository includes the Rust CLI, terminal UI, noninteractive runner, agent engine, app-server, managed daemon, client libraries, protocol and host side of remote control. Python and TypeScript SDKs live under `alts/codex/codex/sdk/`. OpenAI identifies the IDE extension and cloud implementation as closed. Desktop, mobile and hosted relay behavior below comes from documentation where public source does not establish it.

https://github.com/openai/codex/tree/f8cc658d4616a071489aa0d2d67a04b57cb20412

https://learn.chatgpt.com/docs/open-source

**Integration trade-off.** The app-server offers a typed, two-way protocol for history, live output, tools and approvals. The TypeScript SDK in this snapshot starts a server per turn, then resumes the saved thread by ID on subsequent calls (`alts/codex/codex/sdk/typescript/src/appServer.ts`). Jet benefits from keeping a client attached to the long-lived owner instead. That choice brings responsibility for reconnects, protocol version differences and missed events.

## A turn traced through the source

1. **Send.** The terminal routes a prompt through `tui/src/app/user_turn_submission.rs` and `tui/src/app_server_session/user_message_submission.rs`. On a conventional connection with a known active turn it attempts `turn/steer` with that turn ID. An explicit absence of an active turn permits a fresh start. An ambiguous network failure remains unconfirmed. This avoids silently running the same prompt twice.
2. **Admit.** In `app-server/src/request_processors/turn_processor.rs`, `turn_start_inner` submits through `start_or_steer_turn`. The explicit steering path checks `expectedTurnId`. Acknowledgment means the runtime accepted input. The model may consume it later.
3. **Execute.** In `core/src/session/turn.rs`, `run_turn` prepares instructions, checks context pressure, processes hooks, and iterates model requests and tool results. It drains eligible pending inputs before the next sampling request. The delay comes from execution boundaries, including compaction and input availability. There is no universal timer for steering. `core/src/tools/orchestrator.rs` coordinates approval and sandbox decisions for tool execution.
4. **Render.** `app-server/src/bespoke_event_handling.rs` projects runtime events into turn and item notifications. `tui/src/app/thread_event_buffer.rs` combines adjacent text deltas only when thread, turn and item match, bounds memory and tracks pending interactions separately.

https://learn.chatgpt.com/docs/app-server

## History, ownership and remote access

The local thread store writes replayable history through `rollout/src/recorder.rs`. `rollout/src/writer_lock.rs` coordinates writers across processes. Use `thread/list` for discovery, `thread/read` for metadata, and `thread/turns/list` and `thread/items/list` for paginated history. `thread/resume` can rejoin a live thread on the owning server. It also enables replay of outstanding requests.

**A misleading status is possible.** In the app-server request processors, `thread_processor.rs::read_thread_view` consults that server's loaded threads. `thread_lifecycle.rs::set_thread_status_and_interrupt_stale_turns` and `thread_processor.rs::normalize_thread_turns_status` can turn an unfinished stored turn into an interrupted one in the response. If another CLI owns execution, this response alone cannot prove the job stopped. A writer lock alone cannot prove it is actively working either.

The host-side `app-server-transport/src/transport/remote_control/` code enrolls a host, maintains an outbound WebSocket, tracks client and stream IDs, and buffers unacknowledged messages. The documented mobile flow pairs each phone to a host. The host supplies tools, files, credentials and policy. A sleeping host can interrupt access. SSH projects are another entry point.

https://learn.chatgpt.com/docs/remote-connections

## Context, collaboration and interface

The terminal's `tui/src/app/side.rs` creates a fork for a side question, treats inherited history as reference material and surfaces requests from the parent. Its instruction to avoid mutations is advisory. `core/src/agent/control/spawn.rs` supports fresh or forked child context. `core/src/agent/history.rs` filters inherited records. Independent conversation history and isolated filesystems are separate choices.

The terminal dashboard preserves search, filters and selection across refreshes. It groups work needing a decision separately from running and idle work. The activity clock pauses independently of the visible row. Markdown streaming retains incomplete text until a line boundary or completion. See `tui/src/app/agents_overview_view.rs`, `tui/src/status_indicator_widget/timer.rs` and `tui/src/markdown_stream.rs`. Desktop adds in-thread diff comments and worktree isolation for parallel changes.

https://openai.com/index/introducing-the-codex-app/

https://learn.chatgpt.com/docs/environments/git-worktrees

## Companion projects

- **Automation.** `codex-action/src/runCodexExec.ts` wraps batch execution. `symphony/elixir/lib/symphony_elixir/orchestrator.ex` polls an issue tracker, dispatches isolated workers and schedules retries. Symphony is an engineering preview.
- **Extensions.** `plugins` and `community-plugins` provide separate catalogs. The older `skills` repository declares itself deprecated. `role-specific-plugins` is a placeholder. `codex-plugin-cc` provides cross-agent review and delegation. Both OpenAI Agents SDKs contain experimental Codex integrations.
- **Supporting tools.** `codex-universal` is a reference image. `tunnel-client` connects private MCP tools. `euphony` visualizes saved sessions. `openai-codemod` and `codex-security` package specialized coding workflows.

https://github.com/openai/symphony

https://github.com/openai/plugins

## Interface observation in Chrome 01

The CLI walkthrough keeps the working directory and model visible above the prompt, with remaining context beside the editor. This makes a wrong working directory easier to catch before sending. Jet could put the session label and workspace in the same sight line, especially after switching machines.

https://learn.chatgpt.com/docs/codex/cli

## Implications for Jet

1. Persist `(jet_session_id, native_thread_id)`. Codex's `tui/src/backend_id.rs` pairs logical backend and thread but its backend ID lasts only for the process. The native `Thread.sessionId` groups a conversation tree, as defined in `app-server-protocol/src/protocol/v2/thread_data.rs`. Keep it as lineage metadata.
2. Monitor sessions independently of the selected thread, as in `tui/src/app/backend_sessions.rs`. Preserve Jet's existing `observed_turn` distinction between visible and steerable work across connector changes. Show who can approve, whether progress is confirmed or inferred, and when the last update arrived.
3. Test a handoff immediately after a send and during a pending approval. Expect one prompt, one decision, the same draft and uninterrupted selection. Reconcile ambiguous sends with the owning runtime before offering a retry.
