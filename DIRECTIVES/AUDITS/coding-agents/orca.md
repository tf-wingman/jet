# Orca

25 December 2026 · AI assessment for human review · [Comparison](README.md) · [Source inventory](sources.tsv)

**Orca makes parallel coding work easy to supervise.** Give one agent a bug,
let it assign implementation and regression tests to separate workers, then
review their results beside the original request. A phone can surface the
one decision holding up the work. The strongest lesson for Jet is how Orca
keeps the task, the process doing it and the connection to that process
separate.

Orca and T3 Code are close comparisons for different reasons. T3 Code starts
with a durable conversation that can change providers. Orca puts a runnable
workspace, a coordinator and its workers in front of the reviewer. Jet's
opportunity is to follow the **same native thread**, including work started
in a plain terminal, across devices and routes.

## What runs where

The MIT-licensed repository contains the clients, host runtime and relay.
Paths below refer to `alts/orca/orca` at
`e862bd0f76a6`. A snapshot of the development branch can include changes
ahead of packaged releases.

https://github.com/stablyai/orca/tree/e862bd0f76a6f17aa768a40378945e4cd11de924

| Component | Responsibility |
| --- | --- |
| Host runtime | Electron normally hosts `OrcaRuntimeService`. Headless `orcad` exposes the same RPC methods for projects, workspaces, agents, terminals and approvals. |
| Desktop, web and CLI | React uses Electron's preload bridge on desktop and an RPC-backed implementation in the browser. The CLI calls a local socket or named pipe, or a remote WebSocket. Agents use that CLI to coordinate work. |
| Terminal daemon | A detached daemon retains terminal state and scrollback across app restarts. A Rust helper owns pseudo-terminals and child processes. A surviving terminal still needs its execution machine. |
| Mobile | A React Native companion pairs with one or more hosts. It can inspect work, answer requests, edit files and send messages. Each host owns the corresponding agent state. |
| Relay and hosted services | A director assigns hosts to relay servers that forward frames. Relay and push gateway code are public. Production deployment configuration lives in a private repository. The hosted Slack, GitHub and Linear event service exposes a public contract here. Its implementation is absent. |

See `docs/ARCHITECTURE.md`, `src/main/orcad/`, `src/renderer/src/web/web-preload-api.ts`,
`native/orca-terminal-host/` and `cloud/README.md`.

https://github.com/stablyai/orca/blob/e862bd0f76a6f17aa768a40378945e4cd11de924/cloud/README.md

Orca uses dedicated integrations for Codex, Claude and Pi alongside a shared
Agent Client Protocol (ACP) adapter. Each ACP tool can customize launch
arguments, authentication, events and supported actions. A CLI can also run
in a terminal with less integration. That gives Orca broad coverage, but
users need to know which controls work for a given conversation. See
`src/main/runtime/agent-session/installation/structured-agent-runtime-registrations.ts`.

## Three meanings of opening a conversation

| Action | What happens |
| --- | --- |
| Switch a terminal-backed chat to terminal view | The same terminal process continues. Orca changes how it presents the conversation. |
| Open a structured chat in a terminal | The terminal gets a copy. The original chat can continue working. Moving a supported running terminal into structured chat can close that terminal. |
| Find a conversation in Session History | Orca scans native stores and can search indexes on other authorized machines. Resuming can start a fresh process. A conflicting or uncertain owner can prevent a second writer. |

Orca uses agent hooks and terminal title updates to infer whether a
terminal is busy or needs input. Its Codex hook on Unix skips reporting
outside an Orca pane. Its OpenCode 1 terminal
binder skips processes outside the pane's shell ancestry. Orca also defaults
supported Codex terminal launches to separate servers, which limits what
shared-server clients see. Finding a saved transcript proves neither current
activity nor the right to steer.

Source anchors include `src/main/ai-vault/scanners/`,
`src/main/codex/hooks/definitions/codex-hook-command-form.ts`,
`src/main/opencode/session-correlation/opencode-session-binder.ts` and
`src/main/native-chat/conversation-adoption/structured-agent-session-history-adoption.ts`.

https://orca.dev/docs/agents/session-history
https://orca.dev/docs/agents/native-chat
https://orca.dev/docs/agents/codex
https://orca.dev/docs/model/agents-sessions

## One follow-up through the runtime

1. **Accept.** The client sends `agentSession.send`. The host checks the
   operation identity and payload, records the submission and can return a
   pending result. A later provider rejection can appear in the transcript.
2. **Deliver.** Codex uses app-server. A live `turn/steer` carries the
   thread, expected turn and client message IDs. OpenCode runs through a
   private `opencode acp` process. Follow-ups can queue. Forcing immediate
   delivery can interrupt the current prompt, so the UI distinguishes that
   action from steering. Jet already uses OpenCode 2's HTTP steering,
   receipt and inbox APIs. Preserve that capability.
3. **Recover.** After a lost response, mobile can ask
   `agentSession.sendRecorded` about the original client message ID. A
   positive answer includes withdrawn, rejected and uncertain submissions.
   **A host receipt alone cannot confirm execution.** In the lost-reply
   test, the host issues one targeted steer and leaves delivery unknown
   when another turn replaces the first.
4. **Redraw.** A journal generation and sequence number identify the
   client's last consistent view. A changed generation, missing events or
   compacted history trigger a new snapshot. Catch-up includes removals,
   working state and outstanding prompts. The previous transcript stays
   readable while the same conversation reconnects.

Trace `src/main/runtime/rpc/methods/structured-sessions/`,
`src/main/codex/structured/turns/codex-structured-turn-steer.ts`,
`src/main/acp/launch/acp-launch-registry.ts`, `src/main/acp/turns/acp-pending-steers.ts`
and `src/main/native-chat/agent-session-journal/replay/journal-cursor.ts`.
The lost-reply case is in
`src/main/native-chat/agent-session-wire/host/testing/structured-agent-session-queue-batch.test.ts`.

## Mobile routing and remote execution

Orca's phone client keeps one logical connection for a paired host. While
using a healthy relay, it authenticates a direct candidate and measures both
round trips. The direct route must save at least **15 ms and 25%**. With
a 100 ms relay, 75 ms qualifies and 76 ms misses. Normal probes require
three wins spanning at least ten seconds. On joining a new network, two
wins over three seconds can suffice. Cooldowns limit repeated switching. Lost
connections have a separate recovery path.

The new connection authenticates before the old one closes. The client
reattaches subscriptions and ignores callbacks from the previous generation.
It preserves uncertainty about writes that may already have left the device.
This is the part worth borrowing for Jet. Keep Jet's priority order of
localhost, direct SSH, then a configured Jet Server. Use measurements to
compare eligible routes of equal priority.

Two boundaries matter. The phone's `HostProfile` has one optional relay
configuration. Regional servers inside that service differ from Jet's
independently operated relays. And current Orca SSH setup deploys or reuses
a managed `orcad` on the destination. The SSH guide and connection code
clarify older wording about direct SSH in the chat guide. Jet requires
direct SSH to work without installing Jet Server.

See `mobile/src/transport/connection/` for `mobile-endpoint-hysteresis.ts`
and `stable-logical-rpc-client.ts`, `mobile/src/transport/relay/` for
`mobile-direct-path-latency.ts` and `mobile-direct-return-probe.ts`, plus
`mobile/src/host-catalog/host-profile.ts` and
`src/main/ssh/host-server/ssh-host-server-on-connect.ts`.

https://orca.dev/docs/mobile
https://orca.dev/docs/ssh
https://orca.dev/docs/remote-servers

## Parallel agents and bots

**A task can outlive several attempts.** A coordinator creates a run, splits
it into tasks and starts a worker for each attempt. Workers can share a
workspace, use separate Git worktrees or run on paired computers. Mail wakes
the coordinator on a question, report or stop. Task and dispatch IDs bind
reports to the right attempt. A worker can successfully finish an
investigation that finds failing tests. Show the verdict separately from
the completion state. Worktrees isolate file edits, while ports and external
services may still be shared.

**Approval policy deserves its own UI.** The orchestration guide describes
the worker machine applying its setting. In the pinned code, enabling
coordinator approvals on the coordinating computer alone can also permit
a one-time approval with a reason. A local paired-runtime test confirmed
this with a simulated worker. Allowing access for the whole session still
requires a person. Jet should show the deciding account, host, scope and
effective policy beside each request.

**Bots provide continuity across jobs.** A named bot belongs to a computer
and shares memory, skills and automations across its chats. A mention,
issue or scheduled job can become a tracked item with its own worker.
The user can step into that worker's workspace. Orca documents a default
of Full access for new chats unless overridden. Anyone evaluating this
pattern should distinguish who can ask, whose credentials run a command
and who can approve it.

Trace `src/main/runtime/orchestration/`, `src/main/bots/` and
`src/main/runtime/rpc/methods/orchestration/access/worker-approval-access.ts`.
The paired example is in
`src/main/runtime/orchestration/federation/remote-owned/remote-owned-approval.test.ts`.

https://orca.dev/docs/cli/orchestration
https://orca.dev/docs/bots
https://orca.dev/docs/bots/security

## Interaction design and extensions

- **Keep the question near the work.** In the Chrome 01 demo the coordinator
  stays in the center while implementation and tests run in stacked panes.
  The phone groups work by status. Bot Home puts **Needs you** above
  ongoing and planned items. The experimental Activity inbox leaves running
  workers out, keeping the list focused on decisions and results.
- **Anchor feedback.** The browser demo attaches a requested change to a
  postal-code input. Diff comments can go back as one batch. A reviewer can
  identify the exact target without explaining where it is.
- **Render a result in the thread.** An agent can write a scratch HTML file
  and reference it with `::orca-visual{file="chart.html" title="Usage"}`.
  Orca bounds each file to 512 KiB and mounts up to eight per reply. It
  isolates the frame and tightens the policy for embedded local images.
  T3 Code offers explicit preview and publish tools. Jet could display one
  artifact inline on desktop and web, with a title, summary and open action
  in the CLI. See `src/shared/native-chat/visuals/`.

https://orca.dev/
https://orca.dev/docs/activity
https://orca.dev/docs/browser/design-mode
https://orca.dev/docs/review/annotate-ai-diff

The pinned catalogs list **48 official and 1,540 community plugins**.
Official examples include Julia highlighting, themes and an Excalidraw
editor. Of the community plugins, 1,181 have a release that runs Node.js
code as a trusted worker with broad machine access.
Catalog checks establish release identity. They cannot establish whether
the code deserves that access.

Seven community projects were sampled. Ensemble lets agents claim files.
ReviewDock runs parallel reviews. Review Board tracks replies awaiting
human review and Regia surfaces pending decisions. Fleet Monitor and Takt expose machine load
and scheduling. Prismantis coordinates chat, editor and terminal colors.
These are independent extensions. Keep Jet's provider adapters separate
from presentation extensions so installing a theme never grants control
of a Session.

https://github.com/stablyai/orca-plugins
https://github.com/stablyai/orca-community-plugins
https://orca.dev/docs/plugins/overview

## First test for Jet

Start Codex from a shell outside Jet. Open that thread from another
machine, change routes during a tool call, and let the native CLI finish.
Jet should preserve the draft, show who owns the turn and update the same
thread. Repeat with an OpenCode follow-up whose acknowledgement is lost.
Recover its disposition from the inbox before offering any retry. Then
deliver an old completion event and confirm it cannot end the new turn.

**Evidence and limits.** The review covered 24 public checkouts including
older catalog sources and independent plugins. Seven sampled mirror tags
matched their catalog commits. In an isolated source copy, 69 selected
upstream tests passed across 19 files, plus four checks of routing and
replay boundaries. The paired test used local sockets and a simulated
worker. The UI observations come from public demos. We did not run a
signed-in agent, connect physical devices or test the hosted relay.
