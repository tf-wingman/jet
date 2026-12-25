# Google Antigravity

**The strongest reference for Jet is Agent View.** A developer can scan blocked work across repositories, inspect one request and answer it while another conversation stays open. The difficult part is knowing which process owns each turn and what a second client may do.

## What is public

The Google Antigravity organization publishes two repositories. The CLI checkout at `d7c413c` contains release notes through 1.6.4, a demo and shell examples. The Python SDK at `97c5c53` contains its client implementation. Its wheel supplies a compiled Go runtime called `localharness`. Neither checkout contains the full agent engine, terminal UI, desktop, mobile or hosted service implementation. The product observations below rely on Google’s documentation and release notes. The turn trace is a static SDK code review.

- https://github.com/google-antigravity/antigravity-cli
- https://github.com/google-antigravity/antigravity-sdk-python

## One SDK turn, traced through source

Paths in this section start at `alts/antigravity/antigravity-sdk-python/google/antigravity/`.

1. In `agent.py`, `Agent.__aenter__` validates policy coverage for enabled write tools and MCP servers, registers hooks and custom tools, then creates a conversation. The default local policy in `hooks/policy.py` denies shell commands without a confirmation handler. It still permits other tools, including file writes within applicable workspace constraints.
2. `connections/local/local_connection.py` starts the Go process, exchanges length-prefixed configuration over standard streams, then uses a local WebSocket for JSON-encoded protobuf events. This describes the Python client boundary. The product’s remote protocol is separate.
3. `Agent.chat` calls `Conversation.chat` in `conversation/conversation.py`. Its `send` drains a previous turn or waits for idle before sending another prompt. The SDK method therefore cannot be assumed to steer a live turn.
4. `connections/local/event_processor.py` tracks each step by trajectory ID and index. It dispatches hooks and policy decisions, handles requests for input, and tracks usage per trajectory. Only the main trajectory controls the overall idle signal. `receive_chunks` deduplicates tool calls by ID across repeated updates.
5. The recorded history tracks compaction boundaries separately from the model’s active context. Reusing `save_dir` and `conversation_id` restores a conversation across process restarts, as shown in `examples/getting_started/persistence.py` at the SDK root.

- https://antigravity.google/docs/sdk/sessions/

## Product architecture and operating modes

Google describes a common agent engine across the app and CLI. Projects can span repositories and carry scoped settings. The user can choose a new worktree for a conversation. Skills, MCP tools and hooks extend behavior. Explicit deny rules take priority over requests for approval, which take priority over allowances.

- https://antigravity.google/docs/projects/
- https://antigravity.google/docs/permissions/

| Mode | Where execution lives |
| --- | --- |
| Plain `agy` | The default standalone process owns the turn. Another terminal can show the conversation as read-only. |
| `agy agentview` | A shared local server lets several terminals operate on live conversations. Detaching leaves work running. |
| SSH or `agy --hub` | The desktop can provision a server on remote Linux. The CLI can also serve its browser UI locally or over SSH forwarding. |
| Remote Control | A paired browser or mobile client drives a computer that stays awake. A persistent CLI daemon can double as the shared local server. |
| Remote Agents | A Google-hosted environment continues working when the user’s computer sleeps. |

- https://antigravity.google/docs/learn/working-remotely/
- https://antigravity.google/docs/remote-control/
- https://antigravity.google/docs/cli/agent-view/

For editor integrations, `agy acp` exposes conversation management and streaming diffs over standard I/O. Its resume operation omits history replay. An integration trap appears in `alts/antigravity/antigravity-cli/CHANGELOG.md`. In 1.6.4 the Agent Client Protocol list excludes new headless runs until interactive resumption. A known conversation may still exist even when a discovery API omits it.

- https://antigravity.google/docs/ide/extensions/acp/

## Review, context and teams

Agent View groups conversations by urgency. Space previews the latest turn and exposes inline approvals. Read items stay in place during navigation. The supplied `alts/antigravity/antigravity-cli/examples/statusline/statusline.sh` and sibling screenshots show a width-aware status line with distinct activity labels and a separate context meter.

In the app, a changed-file card opens a diff limited to that turn. Files, terminal, browser, plans and child conversations open beside the chat. A browser subagent can reproduce a bug, inspect console errors and capture visual evidence. CLI users can comment on artifact lines from a keyboard-driven viewer.

- https://antigravity.google/docs/review-changes/
- https://antigravity.google/docs/side-panel/
- https://antigravity.google/docs/browser/
- https://antigravity.google/docs/artifacts/

The `/btw` side question runs on copied history and keeps results out of the parent. Its read-only behavior is a model instruction under existing permissions. A fork likewise shares files unless the user arranges isolation.

In the `/swarm` preview, fresh workers receive explicit assignments on a shared board. A verifier checks work, mentions wake idle workers and a monitor detects stalls. Workers share the workspace by default. Concurrent writes and increased quota use are real tradeoffs. For repeatable operations, `/run-workflow` executes a Python script that controls the stages and collects structured worker results.

- https://antigravity.google/docs/commands/btw/
- https://antigravity.google/docs/cli/conversations/
- https://antigravity.google/docs/swarm/
- https://antigravity.google/docs/learn/choosing-an-agent-pattern/

## Interface observation in Chrome 01

In the app demo, a conversation sits beside a live Swarm panel. The panel can show a board, members or a graph. The board records who owns each package and which worker verified it. Separately, the Review example groups staged and unstaged files beside the selected diff. Jet can use that pattern to keep an agent’s claim and the change a person must verify visible together.

https://antigravity.google/
https://antigravity.google/docs/review-changes/

## Implications for Jet

- **Model ownership separately from connectivity.** Switching a Jet session from SSH to a relay must preserve the owner of each live thread. Show whether Jet can observe, steer or approve. Distinguish a missing listing from confirmed deletion.
- **Make attention actionable.** Keep the session list stable and offer a cross-session queue for pending decisions. Show the originating account, host, tool, requested action and affected diff before approval.
- **Separate conversation history from files.** Show which workspace a branch shares. Require an explicit isolation choice before parallel edits. For side questions advertised as read-only, enforce the restriction at the tool boundary.
- **Show where commands run.** Adjacent sources illustrate why. `alts/antigravity/images/agy/worker.go` connects sandboxed tools to a managed agent loop, while `alts/antigravity/images/agy-cli/Dockerfile` packages a local CLI. `alts/antigravity/scion/harnesses/antigravity/dialect.yaml` maps provider events into shared lifecycle events. The separate Gemini CLI repository documents migration and cannot establish Antigravity internals.

- https://github.com/agentexecutor/images
- https://github.com/GoogleCloudPlatform/scion/tree/main/harnesses/antigravity
- https://github.com/google-gemini/gemini-cli
