# T3 Code

**The closest comparison for Jet is a product that manages other agents.** T3
Code lets a developer start work on one machine, approve a command on a phone
and review the resulting diff at a desk. The host keeps running the agent.
Its most transferable design is how it tracks which work survived a dropped
connection and which decisions still need a person.

Reviewed 25 December 2026. Source paths below are relative to
`alts/t3code/t3code` at `8ac4eb31593b`. This assessment uses source, test cases,
official documentation and product screenshots. It includes no live benchmark.
https://github.com/pingdotgg/t3code/tree/8ac4eb31593be4164d257f8b3fdbbb3d053e3693

## Architecture observed in source

An **environment** is a server with its own workspace access, credentials and
state. It contains projects and durable application threads. A provider
instance is a particular configuration of a driver. A provider session is
the runtime serving a conversation. That runtime can exit or change while
the T3 thread survives. Jet's proposed Session instead identifies one coding
agent under one OS account on one host, with many native threads.

- `apps/server` owns processes, terminals, Git worktrees, files, scheduled
  jobs, MCP tools and SQLite persistence. The CLI can keep it running as a service.
- `apps/web`, Electron in `apps/desktop` and React Native in `apps/mobile`
  share typed contracts and connection state through `packages/contracts`
  and `packages/client-runtime`. Desktop can also host a server.
- `packages/provider-core/src/server/ProviderAdapter.ts` defines lifecycle,
  capabilities and control. The registry in `apps/server/src/provider`
  separates configured accounts. Native Codex, OpenCode and other drivers
  coexist with a generic Agent Client Protocol adapter.

https://github.com/pingdotgg/t3code/blob/8ac4eb31593be4164d257f8b3fdbbb3d053e3693/docs/internals/01_architecture.md

### One turn through the system

1. For an existing thread, `startThreadTurn` in
   `packages/client-runtime/src/operations/commands.ts` allocates a command
   ID, stages attachments and sends `message.dispatch`. A bounded retry after
   socket loss reuses the ID.
2. `apps/server/src/ws.ts` calls `ThreadMessageIntake.dispatchCommand`.
   In `apps/server/src/orchestration-v2/`, `Orchestrator.ts` decides how to
   start, steer or queue the message. `EventSink.ts` commits the receipt,
   events, updated views and pending work together. Acknowledgement means
   the server recorded the request. Agent execution is a separate step.
3. `EffectWorker.ts` runs `provider-turn.start` through
   `ProviderTurnStartService.ts`. `Adapters/CodexAdapter.ts` uses Codex
   app-server calls such as `turn/start` and `turn/steer`. OpenCode 2 has its
   own steering behavior in `packages/provider-opencode/src/server/v2/adapter.ts`.
   It can background eligible blocking tools after accepting a steer.
4. `ProviderEventIngestor.ts` normalizes provider updates. The client can
   show the agent finished while Git checkpoint capture still runs. On
   reconnect, `ShellStream.ts` checks the event log ID and sequence number,
   then supplies changes, replay or a fresh snapshot. A partial sidebar
   listing cannot establish that a missing thread was deleted.

## Remote control and its limits

The shared supervisor in `packages/client-runtime/src/connection/supervisor.ts`
owns retries per environment. A better direct route can connect before the
current one closes. T3 Connect brokers credentials and tunnel setup through
`infra/relay`. Routine HTTP and WebSocket traffic goes to the environment's
tunnel hostname. Desktop also supports SSH. See
https://t3.codes/docs/remote-access

Two details matter for Jet. In that same connection directory, `routes.ts`
uses a single ID, `relay`, for T3 Connect. Its automatic upgrade check in
`supervisor.ts` and `driver.ts` probes HTTP endpoints and skips SSH targets.
Jet needs independent relay identities and an explicit test for switching
back to SSH while a working relay remains connected.

## Product behavior and UX

The desktop screenshot in `.github/readme/hero.webp` puts approval and completion labels beside
thread titles. A collapsed work duration keeps the answer readable, with
changed files underneath. The phone shows the command and approval choices
together. The right panel can hold a terminal, diff, browser or side chat.
Selecting diff lines adds review comments to the composer. One prompt can
also launch separate model comparisons in isolated worktrees.
https://t3.codes/docs/thread-sidebar
https://t3.codes/docs/diffs

Supervision depends on what the provider can enforce. The guide lists
Full access as the new-thread default. A managed policy can restrict it.
Selecting Auto delegates approval review to Codex where available, while
OpenCode falls back to asking. Jet should show the effective policy beside
the action, including whether an approval applies across the workspace.
https://t3.codes/docs/permission-modes

T3 distinguishes provider-native children, inspected read-only, from T3
delegates with their own composer. Delegates can run on a linked machine
and inherit a permission ceiling. Side chats inherit context while the
parent continues. Switching providers transfers selected history and drops
reasoning traces, live tool state and attachments. A route change should
never incur this loss.
https://t3.codes/docs/subagents
https://t3.codes/docs/portable-handoffs

The main repository includes the relay and all client applications. Four
accompanying T3 forks supply web Markdown (`pierre`), mobile Markdown and
navigation (`enriched-markdown`, `react-native-screens`) and speech
(`audio.cpp`). T3 uses a WebAssembly parser with structured file links in
`apps/web/src/markdown/wordsHast.ts` and a separate mobile fallback for
unsupported code languages in `apps/mobile/src/native/HighlightedCodeBlock.tsx`.
That gives Jet a useful parity test. Open the same streamed reply with a
file link, table and unfamiliar language on every client and compare copy,
selection, wrapping and navigation.

## Interface observation in Chrome 01

The phone preview puts the machine name under each thread. The desktop guide shows the right panel opening another thread beside the original. In Jet, a reviewer comparing two similarly named threads needs account, host and coding tool in each pane, even when both use the same relay.

https://t3.codes/
https://t3.codes/docs/thread-sidebar

## What Jet can apply

1. Separate `Target` in Jet's `service/src/jet/state.py` into a stable
   session and its routes. Keep the native thread ID and command journal
   stable across handoffs. Let each client choose a route independently.
2. Show connection health, thread freshness and authority to act separately.
   An externally started Codex turn can be visible and active even when
   Jet cannot approve or steer it. Tie pending decisions to their owner.
3. Test one difficult transition before expanding provider support. Drop
   SSH after sending a prompt, change relays, then restore SSH. Assert one
   provider turn, one visible reply, the same draft and no stale approvals.
   T3's `packages/client-runtime/benchmarks/routingAndFailover.test.ts`
   demonstrates how to exercise unstable routes with a fake clock.
