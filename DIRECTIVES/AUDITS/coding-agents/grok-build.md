# Grok Build

**Grok Build separates supervising a task from running it.** Its dashboard surfaces pending decisions across many agents. Its SDK shows how to reconnect to work without sending a prompt twice.

## Source boundary

On 30 November 2026, Cursor became Grok Build’s desktop app. The unified 2.x terminal retained Grok’s interface and adopted an updated Cursor agent runtime. The public Rust checkout at `alts/grok-build/grok-build` (2bdd1d6, 29 September) predates that change. It documents the earlier runtime. The newer public SDK Bridge exposes a protocol and example adapter. The public repositories reviewed did not contain the current desktop implementation, production runtime or hosted service internals. This assessment combines static review with official documentation.

https://grok.com/news/cursor-is-now-grok-build
https://github.com/xai-org/grok-build

## One turn through the public SDK Bridge

The bridge embeds the TypeScript SDK and serves Connect RPCs locally. Its published interface retains the Cursor name. Paths here start at `alts/grok-build/sdk-bridge` (7b46feb, SDK 1.7.0).

https://docs.grok.com/build/agents-window/sdk/bridge

1. In `examples/python-adapter/cursor_adapter/`, `_client.py` creates a local agent with a model and working directories or resumes an agent ID. `_agent.py` calls `Send` once per message and returns a `Run`.
2. In `_run.py`, `Run._ingest` captures the run ID, tool and assistant messages, optional deltas, completed steps and the terminal result. When enabled, the host receives separate custom tool and approval callbacks through `proto/sdk/v1/sdk_custom_tool_callback_service.proto`.
3. Closing a stream can leave the run executing. The client can recover via `ObserveRun` or wait for the outcome via `WaitLiveRun`. Despite a broad comment in `proto/sdk/v1/sdk_agent_service.proto`, the implementation guide and sample warn against using a live `Send` offset to resume durable playback. Doing so can skip events. Resume from the last **observation** offset for that run, or replay and deduplicate.
4. The same protocol defines three steering outcomes. A running agent accepted the text, the service already queued a follow-up, or the caller should send a follow-up. Only the third calls for another send. Check capabilities because availability varies by version and account.

https://github.com/cursor/sdk-bridge/blob/7b46feb1159b7e973a331fed34d7a7c4c39ff8d5/docs/streaming.md
https://docs.grok.com/build/agents-window/sdk/changelog

## What the original Rust runtime reveals

Under `alts/grok-build/grok-build/crates/codegen/`, `xai-grok-shell/src/agent/mvp_agent/acp_agent.rs` looks up the session, serializes dispatch, assigns a prompt ID and handles queued versus immediate input. In the shell’s `src/session/acp_session_impl/turn.rs`, the session actor calls the sampler, executes requested tools and tracks repeated calls to break unproductive loops. `xai-grok-tools` implements operations and `xai-grok-workspace` handles filesystem and execution.

The shell’s `src/agent/roster.rs` defines a compact list and incremental changes with explicit removals. `src/session/storage/mod.rs` separates the conversation, updates, plan and summary. `src/relay/sync.rs` stores a synchronization cursor. This separation lets a dashboard show activity without replaying every transcript.

## Companion projects

- The optional Orchestrate plugin models a dependency graph, rejects cycles and self-verification, and lets a planner define independent checks on the worker’s branch. A reviewer can test a reported latency improvement after handoff. See `alts/grok-build/plugins/orchestrate/skills/orchestrate/scripts/schemas.ts`.
- `alts/grok-build/plugin-marketplace/.grok-plugin/plugin-index.json` catalogs skills, hooks and MCP servers before installation. The Claude Code plugin in `alts/grok-build/grok-build-plugin-cc/plugins/grok-build/scripts/grok-bridge.mjs` launches the CLI and tracks jobs by process and log. That bridge has a different view of progress than an SDK consumer with a durable run ID.
- `xai-sdk-python`, `xai-sdk-ts`, `xai-proto` and `xai-cookbook` cover the adjacent Grok model API. The cookbook’s `examples/bug-report-to-fix` demonstrates a separate loop for reproducing a defect, adding a failing test and verifying the fix.

## Product and interaction design

- **Terminal.** Select a dashboard row to preview recent work, answer a permission request or queue a message without opening the whole conversation. In the earlier pager source, `xai-grok-pager/src/views/dashboard/row_activity.rs` prioritizes pending decisions over summaries. `src/app/edit_highlight_worker.rs` paints the changed lines first and refines syntax colors off the UI thread using file context.
  https://docs.grok.com/build/features/dashboard
- **Control and context.** Tool approval and filesystem or network restrictions are independent. Conversations persist across terminal, headless and ACP modes. A fork can use a separate worktree. Compaction preserves space, and rewinding the transcript leaves files untouched.
  https://docs.grok.com/build/features/permissions
  https://docs.grok.com/build/features/sessions
- **Desktop and web.** The Agents Window separates supervision from editing. Projects give each member a coordinator and workers. Agents share project materials and can react to issues or schedules. The terminal also supports direct messages between agents. The higher-level `@grok/agent-sdk` adds evaluation and deployment on top of the coding harness.
  https://docs.grok.com/build/agents-window/agent/projects
  https://docs.grok.com/build/agents-window/agent-sdk
- **Execution location.** A paired phone can steer a running TUI session on its original machine. This path does not support computer-to-computer control. Cloud send hands work to a new environment and can push uncommitted changes to a branch. Even self-hosted worker pools may leave the agent loop in the vendor cloud. See `alts/grok-build/cloudflare-workers/src/controller.ts` and `alts/grok-build/k8s-workers/README.md`.
  https://docs.grok.com/build/features/remote-control
  https://docs.grok.com/build/whats-new

## Interface observation in Chrome 01

The desktop demo separates shared project briefs from repository conversations in the sidebar. The composer shows whether the current work is local. Both cues matter when the same change can involve several repositories or a remote worker. Jet could show the execution host there and keep the selected connector in session details.

https://grok.com/product/build

## Implications for Jet

1. Keep Jet session, native thread, run and connector identities separate. Persist replay positions by run and stream type. Test a route change just after a follow-up is queued, checking for one message and one resulting run.
2. Show pending decisions first, then live activity, then the last outcome. Keep replies and approvals bound to their original thread during refreshes.
3. Label where commands run. A connector change should preserve the execution host. Request explicit approval for a handoff that copies a workspace elsewhere.
