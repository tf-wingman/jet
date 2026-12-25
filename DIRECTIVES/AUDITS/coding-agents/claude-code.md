# Claude Code

**The strongest idea for Jet is how Claude separates work from the screen showing it.** A user can glance at a waiting question, reply without opening the transcript, then attach to the worker for a full review. The useful abstraction is a task with a lifecycle independent of its terminal.

## What the public code establishes

The 2026-12-25 snapshot covers Claude Code 2.1.358, Python Agent SDK 0.2.205 and the TypeScript SDK 0.3.358 release notes. The public Claude Code repository includes seven shipped TypeScript mods, their event interfaces and tests. The full CLI engine, hosted control service and desktop implementation are absent. The Python SDK exposes the process boundary in detail. The TypeScript repository contains examples, scripts and release materials. Product behavior below comes from Anthropic documentation unless a source path is given. No authenticated product session was exercised.

https://github.com/anthropics/claude-code/tree/49394378c5431239292cd9091db22e319cd18b45/mods

### Trace of one SDK turn

Anthropic describes a loop of gathering context, acting with tools and verifying the result. For a failing test, Claude can locate the file, inspect it, edit it and rerun the test. The public SDK shows how another program drives that loop. Repository names below are relative to `alts/claude-code/`. This trace starts in `claude-agent-sdk-python/src/claude_agent_sdk/`.

1. `ClaudeSDKClient.connect()` in `client.py` normally launches the bundled CLI through `_internal/transport/subprocess_cli.py`. The transport uses streaming JSON over standard input and output. The client starts the reader and initializes callbacks before submitting a prompt.
2. `ClaudeSDKClient.query()` writes a user message. In `_internal/query.py`, `Query._read_messages()` separates ordinary events from control requests, cancellations, transcript mirroring and task lifecycle events. A permission request carries a request ID. `_handle_control_request()` routes it to the permission callback and sends a correlated answer. Cancellation withdraws a pending request.
3. `_internal/message_parser.py` converts the stream to typed messages. By default `receive_response()` ends on the first result. With `wait_for_background_agents`, the reader can continue through follow-up results until idle. Tests in `tests/test_receive_response_background.py` at the SDK root cover stale idle events, overlapping prompts and old CLIs without state events.
4. With a custom session store, `_internal/transcript_mirror_batcher.py` batches writes and flushes on results or size thresholds. Failures can leave the mirror behind the local transcript. A client reading the mirror alone could miss recent progress.

https://github.com/anthropics/claude-agent-sdk-python/tree/6194733ee06e0a032d1c34afaafe0363d23aeb1e

### Ecosystem

The GitHub integration consumes the TypeScript SDK in `claude-code-action/base-action/src/run-claude-sdk.ts`, collecting the session ID and final result for CI. The `claude-plugins-official/plugins/feature-dev` plugin packages exploration, architecture and review as distinct agent roles. Skills supply reusable instructions, MCP exposes tools and hooks handle lifecycle events. Claude evaluates permission rules in deny, ask, allow order. The separate `sandbox-runtime/src/sandbox/sandbox-manager.ts` coordinates OS restrictions and network filtering.

https://code.claude.com/docs/en/permissions

## Working across sessions and devices

**History and context.** A Claude session maps to a Jet **thread**. Local history lives in project-scoped JSONL files. Resume retains the ID, while branching copies history to a new one. Automatic compaction can lose details, so persistent project instructions and on-demand skills serve different purposes. File checkpoints cannot undo remote side effects.

https://code.claude.com/docs/en/how-claude-code-works

**Supervision.** A local supervisor runs each background conversation in its own process. The supported `claude agents --json --all` interface distinguishes job state, process status and the reason for waiting. A job can be working while it waits on CI. A job needing permission is blocked. An ordinary completed reply is done. In Agent View, Space previews output or the exact question and allows a reply. Enter attaches to the full conversation.

https://code.claude.com/docs/en/agent-view

**Coordination.** Subagents can return focused summaries. Experimental teams coordinate peers through shared tasks and direct messages, with extra token and coordination costs. Interactive teams are unavailable in headless SDK runs. Dynamic workflows keep branching and intermediate results in a reusable JavaScript program, outside the parent context. Projects, in public beta, add a coordinator that sends work to new or existing threads and collects approvals and pull requests in one overview.

https://code.claude.com/docs/en/agent-teams
https://code.claude.com/docs/en/workflows
https://code.claude.com/docs/en/claude-projects

**Remote Control.** A local process registers and polls outbound over HTTPS. Anthropic streams interaction to browsers and phones and stores transcripts for synchronization. Execution stays on the host, which must remain available. Cloud sessions execute separately. In some cases a local `/resume` redirects subsequent messages without updating the remote title or earlier history.

https://code.claude.com/docs/en/remote-control

## Interaction design worth studying

- Ordinary follow-ups queued during tools enter at the tool boundary. The user can recall pending text. A terminal `/btw` overlay uses existing context without tools and leaves the main history untouched. Desktop supports split views, optional worktrees and a task pane.
- The shipped diff mod checks width, checkpointing and user dismissal before automatically opening on a successful main-agent edit. It waits for actual changes, tracks repository changes while visible and lets the user inspect earlier turns. Inspect `claude-code/mods/diff/hooks/register.ts` and `tests/register.test.ts` within that mod.

https://code.claude.com/docs/en/interactive-mode
https://code.claude.com/docs/en/desktop

## Interface observation in Chrome 01

The Agent View example puts a count of waiting, active and completed sessions above the rows. A blocked row shows the actual question. Completed rows can show a pull request or a concrete outcome. That saves a trip through the transcript just to find out whether the user needs to act.

https://code.claude.com/docs/en/agent-view

## Lessons for Jet

1. Give each thread separate fields for connection health, job state, active turn, background workers and pending decisions. Show a short question with an inline answer when intervention is required. Retain the target thread ID if the list reorders.
2. Bind sends and approvals to the verified Jet session, native thread and pending request. Recheck them on reconnect. Offer observation when authority to act is uncertain.
3. The third-party ACP v2 preview in `claude-agent-acp/src/v2/` offers a useful comparison. `replay-hold.ts` buffers live updates through history replay. `prompt-keys.ts` recognizes retries from stored messages, but a failed history read can count as a missing key. For Jet, keep an uncertain send pending until reconciled. These lessons apply to Codex and OpenCode today.

https://github.com/agentclientprotocol/claude-agent-acp/tree/05afa93df5a006b5033231cef59b18e7f893ab86/src/v2
