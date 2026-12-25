# Pi

**Pi separates the agent loop from the product around it.** The CLI lets an
individual customize how the agent works. Pi Durable adds recovery for
long-running work. Pi Roam, currently in alpha, uses Durable to let several
people follow and direct agents from different devices. Within Pi, Roam most closely resembles Jet. https://pi.dev/

Source review on 2026-12-25. Paths below are relative to the main checkout
under `alts/pi/pi` unless another repository is named. The CLI manifest reads
`1.11.0`. Observations come from code, tests and published interfaces. No
live model calls or service reliability measurements were made.
https://github.com/earendil-works/pi/tree/f925ebc1f8d8ed718a105937e4647ceff3642ac2

## How a coding turn works

1. In `packages/coding-agent/src/core/sdk.ts`, `createAgentSession` assembles
   an agent, session manager and model runtime. The terminal, print and JSON
   modes, subprocess RPC and TypeScript SDK share this machinery.
2. `AgentSession.prompt` in `packages/coding-agent/src/core/agent-session.ts` prepares input and
   resources. The active history branch, project instructions, available
   tools and skill descriptions shape the request. Pi loads detailed skill
   instructions on demand. The default tool set is read, bash, edit and
   write. MCP and optional code mode let a model search and combine tools
   and filter results before they consume context.
3. `packages/agent/src/agent-loop.ts` runs the model and tool cycle.
   `streamAssistantResponse` exposes incremental messages through a stream
   configured with Pi AI. `executeToolCalls` handles parallel or sequential
   execution. The loop consumes steering input after the current turn's
   tool results. It checks follow-ups when it would otherwise stop.
4. Command acknowledgement, model completion and idle are distinct. The
   JSONL RPC channel runs over a child process's standard input and output.
   It controls that child. Reading a saved transcript alone cannot establish
   live control over a separately launched process. RPC
   reports `started`, `queued` or `handled`. A command handled by an extension
   may launch no run. After `agent_end`, retries or compaction can still
   continue. `agent_settled` signals the end of automatic work. See
   `packages/coding-agent/test/rpc-prompt-response-semantics.test.ts` and
   https://docs.earendil.com/pi/latest/rpc

## Context and interaction

The CLI stores each conversation as parent-linked JSONL entries.
`buildSessionProjection` in `packages/coding-agent/src/core/session-manager.ts`
reconstructs model context. Compaction preserves original entries.
`/tree` explores alternatives in place, `/fork` starts a separate conversation
at an earlier user message and `/clone` copies the active branch. A branch
summary can carry selected findings across the split. https://docs.earendil.com/pi/latest/sessions

The terminal uses differential rendering in `packages/tui`. Shaded rows
distinguish tool calls from user input, Ctrl+O expands details and the
footer shows context usage, cost and model. Enter steers, Alt+Enter schedules
later work and Alt+Up recovers queued text for editing.

In a separate Earendil extension,
`pi-review-loop/src/controller.ts` records a checkpoint when the user submits
feedback. Reviewers can then see only changes since their last pass, even
when the Git baseline predates several reviews.
https://docs.earendil.com/pi/latest/usage and https://github.com/earendil-works/pi-review-loop

## Remote control and coordination

Roam runs a personal server and a worker per active session. Chord links
the browser, server and workers. The browser can show a file or terminal
beside the conversation. Desktop shells live in `apps/roam-mac` and
`apps/roam-windows`. The optional Radius service provides remote access.
Separately, `packages/env` can run tools over SSH while the agent worker,
state and model credentials stay on the original machine. A remote workspace
therefore does not prove the agent itself runs remotely. https://pi.dev/roam

In `apps/roam/plugins/sessions/agent-conversation.ts`, readers share one
subscription per conversation. The worker scopes a submission key to its
sender. `packages/durable/src/harness/submissions.ts` looks it up within the
conversation. Roam's `apps/roam/plugins/sessions/test/agent-conversation.test.ts` checks that a
retry from one person produces one input while two people reusing a key both
get through. This prevents duplicate submissions. External tool effects still
need their own recovery rules. Durable also batches partial output, so a crash
can lose roughly the latest second of streamed text at default settings.
https://pi.dev/durable

In `apps/roam/plugins/subagents/subagents-bar.tsx` a small control above the
composer summarizes activity using server data without waking the worker.
Expanding it groups failures, active children and completed work. Each child
opens in a tab with its own tools and composer. Stopping the
main conversation leaves children running. The CLI instead delegates this
workflow to extensions such as https://github.com/nicobailon/pi-subagents

## Extensibility and limits

Earendil distributes separate workflow extensions. For instance,
`pi-chat` connects Discord and Telegram channels to sandboxed sessions,
while `pi-claude-code` routes model requests through another CLI and keeps
tool execution in Pi. The distinction between a model provider and the
agent that owns a conversation matters for Jet. https://github.com/earendil-works/pi-claude-code

The independent OpenClaw project still uses Pi's terminal components and
reads its saved conversations in `openclaw/extensions/acpx/src/pi-session-catalog.ts`.
OpenClaw now owns its agent runtime. https://docs.openclaw.ai/pi

CLI extensions run inside the process with its privileges.
Project trust controls resource loading. Isolation requires additional
measures such as Gondolin, which can run built-in tools in a micro-VM.
https://docs.earendil.com/pi/latest/security and https://github.com/earendil-works/gondolin

## Interface observation in Chrome 01

The terminal demo shows a user asking for a to-do widget, the agent writing a small extension and the user reloading it. The new UI lives above the editor. That placement lets a user inspect progress while still typing the next instruction.

https://pi.dev/cli

## What Jet can borrow

- Keep Jet's session ID tied to the agent, account and host. Track the
  execution folder, native thread, active route and viewer's read position
  independently. A Pi CLI conversation corresponds to a Jet thread.
- Extend Jet's command journal across route changes. Preserve the sender and
  request key when reconnecting, then reconcile uncertain sends with the
  provider. Test a lost reply immediately after acceptance.
- Keep work status visible through tool calls, retries and compaction. In
  `apps/roam/plugins/sessions/status.ts`, `markOf` prioritizes working over unread.
  Make each queued message recoverable and show which children remain active.
- Offer **Since last review** alongside the full Git diff. A reviewer returning
  on another device should know exactly what changed while they were away.
