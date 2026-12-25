# Coding agents and what Jet can learn

25 December 2026 · AI research for human review · [Source inventory](sources.tsv)

**Jet's opportunity is continuity.** Start in a native CLI, find the same
thread on another device and see exactly what you can control. T3 Code is
the closest product comparison. OpenCode and Codex show where that promise
gets difficult.

## 1. Architecture and product comparison

| Assessment | Architecture and product strength | What to watch |
| --- | --- | --- |
| [Pi](pi.md) | Extensible agent loop, branching history and shared workers in Roam. | Retries or compaction can continue after a turn ends. |
| [OpenCode](opencode.md) | A shared service feeds four clients. Mobile tests several routes. | The inbox can retain a prompt even when the event stream cannot replay it. |
| [Claude Code](claude-code.md) | A local supervisor runs background jobs. Users can answer questions from Agent View. | A reply can arrive while child agents keep working. |
| [Antigravity](antigravity.md) | A shared CLI server, a live team board and per-turn diff comments. | A separate CLI process can leave a conversation visible but read-only. |
| [Grok Build](grok-build.md) | Projects coordinate workers. The SDK Bridge separates sending from observing a run. | A dropped stream can leave work running. Live and replay offsets differ. |
| [Codex](codex.md) | App-server exposes threads, turns, items and approvals. Users can steer a specific turn. | Another process can report an interruption while the owning CLI still works. |
| [T3 Code](t3code.md) | One host service coordinates providers. Clients recover via command receipts and replay. | Its single relay ID would collapse Jet's independently configured relays. |

## 2. What Jet can apply

**Keep the session stable.** Split Jet's [saved target](../../../service/src/jet/state.py)
into a durable session and individually identified routes. Keep history and
drafts keyed by `(session_id, native_thread_id)` across route changes.

**Show who can act.** Jet's [Codex observer](../../../service/src/jet/connectors/codex/adapter.py)
already distinguishes observed and steerable turns. Surface that distinction
as **Running in Codex CLI · View only** or **Needs approval · Run tests**.
Let users inspect blockers and diffs without leaving their current thread.

**Reconcile before retrying.** Carry the [command journal](../../../service/src/jet/runtime.py)
across routes. Check the native inbox, transcript and pending decisions
against the original request ID. Keep unconfirmed sends visible.

**Make parallel work reviewable.** Show each worker's scope, changed files
and verification result. Flag shared workspaces before concurrent edits.
Offer a diff since the last review.

### A practical test for Jet

Start a thread in OpenCode as `stk@atlantis`. From Endurance, send a follow-up
and lose SSH before the acknowledgement. Open Jet locally on Atlantis, answer
an approval there, change relays on Endurance, then restore SSH. Both clients
should converge on one thread, one accepted follow-up and one resolved
decision. Repeat with a separately owned Codex CLI turn and check that Jet
reports the limits of its control. These are proposed tests.

## Evidence and limits

Seven researchers examined 103 public checkouts, including SDKs and supporting
projects. Each assessment traces a turn using available source and identifies
documentation-only claims. Claude Code and Antigravity expose partial source.
Grok Build's public Rust snapshot predates its Cursor integration. Chrome 01
review covered public demos and documentation. We did not run authenticated
agents or benchmark models. Jet's scope stays with Codex and OpenCode.
