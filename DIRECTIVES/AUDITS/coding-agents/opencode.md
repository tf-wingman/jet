# OpenCode

**OpenCode’s strongest lesson for Jet is how to keep a conversation usable when a client disconnects halfway through a turn.** The server owns execution. Clients separately track what the user tried to send, what the server accepted, what the agent has read and what requires attention.

## Source and product boundaries

Reviewed on 2026-12-25. The OpenCode development checkout reports 2.6.7. The code paths below start in `alts/opencode/opencode/packages/` unless otherwise stated. This is a static review of source, tests, official documentation and UI examples. No live agent or paid service was exercised.

https://github.com/anomalyco/opencode/tree/990ce89a6a615c017e76714a9612e4e5ae9bcf53/packages

The normal CLI shares a per-user background server. The full-screen TUI, minimal terminal client, scripts and browser can all use that service. The desktop client also supports multiple servers. One OpenCode “session” corresponds to a Jet **thread**. The shared service is the closest analogue of a Jet **session**. A standalone CLI or Agent Client Protocol process can own a private server. `GET /api/session/active` only describes work owned by the responding process.

https://opencode.ai/docs/cli/
https://opencode.ai/docs/cli/acp/

TypeScript and Effect separate HTTP contracts in `protocol`, handlers in `server`, execution in `core`, and provider calls in `ai`. The client connects to a running service. The SDK embeds the router in process. Plugins add behavior, and Models.dev supplies model metadata. The optional hosted Console adds inference, policies, budgets and workspace integrations, including access from other coding tools. Its operation here is documented, with public client integrations available for inspection.

https://opencode.ai/docs/build/
https://opencode.ai/docs/console/

The monorepo also houses a terminal process daemon and experimental scheduled jobs. Separate repositories cover the Rune UI framework, OpenTUI, Psychoscript, mobile, OpenTunnel and OpenCode Drive. Optional plugins offer alternative worktree strategies, including Rift and Lane. The mobile apps and Rune desktop have replaced earlier separate Android and desktop repositories in this review.

## Follow one prompt

1. The terminal composer in `tui/src/component/prompt/index.tsx` shows the outgoing prompt immediately. On rejection it can restore the draft while protecting newer typing.
2. `server/src/handlers/session.ts` forwards `POST /api/session/:sessionID/prompt` to `Session.prompt` in `core/src/session/session.ts`. It checks the message ID for a previous admission, prepares attachments and skills, records the item in the inbox and wakes execution. HTTP success confirms admission. Retrying an existing ID with different text keeps the first submission, so an edit needs a fresh ID.
3. `SessionRunCoordinator` serializes work per conversation and lets separate conversations run concurrently. Enter steers a busy agent. `SessionInbox.plan` and `SessionRunner.reach` deliver steering input between steps. Multiple steers can arrive together. Explicitly queued prompts wait for the next turn.
4. `SessionRunner.drain` in `core/src/session/runner/llm.ts` prepares model steps and tools. The event bus and `core/src/session/projector.ts` update SQLite records for messages, parts, usage and pending inputs. Live text fragments are temporary. A completed text part carries the full text.

The tests in `core/test/session-prompt.test.ts` and `core/test/session-inbox-plan.test.ts` cover retries and ordering.

**Recovery has a trap.** The global `/api/event` stream can lose events on disconnect. The experimental per-thread log accepts a cursor, but `core/src/bus.ts` defaults event payload retention to off. A sequence can advance while no payload is available to replay. See `core/test/bus.test.ts` and `server/src/routes.ts`. Even a successful stream reconnect warrants fresh activity, transcript, inbox and approval reads.

https://opencode.ai/docs/build/client/

## Agent behavior and interaction design

- **Context.** The terminal’s `/btw` uses a single generation with current context. Its answer opens in a copyable dialog and stays outside history, although usage still counts. Forking creates a conversation with copied history. Background compaction prepares a summary and preserves recent verbatim context, about 15,000 tokens by default.
  https://opencode.ai/docs/cli/tui/
  https://opencode.ai/docs/compaction/
- **Delegation.** Build can edit project files. Plan can write designated plans while restricting project edits. General and Explore run in fresh child conversations and report back when idle. Action and resource rules govern tool access. Code Mode uses Psychoscript to compose host tools, including MCP tools, with individual permission checks. A child conversation alone provides no filesystem isolation.
  https://opencode.ai/docs/agents/
  https://opencode.ai/docs/tools/
  https://opencode.ai/docs/permissions/
- **Review.** Solid and OpenTUI power the keyboard-driven terminal. The Rust and Rune desktop and browser code places conversation, test results, file navigation and split diffs together. In `desktop/crates/session-view/src/run_state.rs`, shared state distinguishes shell work, retries, waiting on subagents and waiting on the user. The outbox in `desktop/features/inbox/src/send_failed/` checks receipts before repeating a send after a lost response.

## Mobile and remote access

OpenCode supports one-use pairing links and SSH forwarding. Its documented OpenTunnel setup keeps one tunnel per device. The separate mobile notification relay forwards alerts to APNs or FCM. The experimental machine link for running tools elsewhere is another subsystem.

https://opencode.ai/docs/cli/web/
https://github.com/anomalyco/opencode-mobile/tree/d69d73fecc6e42e604935010a5dd6aa18b0e854f

The SwiftUI app restores the cached transcript while it refreshes. Its drawer distinguishes blue unread markers from orange requests for input. The Android client uses Jetpack Compose. In `alts/opencode/opencode-mobile/android/server/src/main/kotlin/ai/opencode/server/`, `ServerLink.kt` races verified addresses, giving preferred candidates up to 1.5 seconds’ head start. The winner stays in memory. `OpenCodeServer.kt` derives the saved identity from username and sorted addresses. `EventBatcher.kt` groups text updates and sheds offscreen deltas under load while preserving completion events.

## Interface observation in Chrome 01

The desktop demo keeps a live browser beside the agent while each task has its own tab. The phone demo narrows the same workflow to session selection, a voice exchange and its outcome. Jet could preserve the selected thread across screens and tailor the controls to each device.

https://opencode.ai/desktop
https://opencode.ai/mobile

## What Jet should borrow

1. Retain Jet’s existing prompt IDs and history checks across route changes. Test a lost acknowledgement and an approval answered on another client during handoff.
2. Keep the Jet session ID independent of the addresses that happen to work today. Track server ownership and connector health separately from agent activity.
3. Show the last known transcript immediately, mark stale state and give requests for input priority over unread replies. Test the full sequence with simulated providers and delayed events, as OpenCode Drive does for scripted UI runs.

https://github.com/anomalyco/opencode-drive
