# Coding agents and what Jet can learn

25 December 2026 · AI research for human review · [Source inventory](sources.tsv)

[Compare 41 proposed Jet capabilities across Codex, Claude Code, OpenCode and Antigravity](feature-matrix.md)

[Continuing a Codex or OpenCode thread on another host](thread-portability.md) · 1 January 2027 · Tested all four transfer directions

**Jet's opportunity is continuity.** Start in a native CLI, find the same
thread on another device and see exactly what you can control. T3 Code is
the closest reference for recovering a conversation after a disconnect. Orca
shows how to supervise parallel work and change connections while a task
continues. Codex and OpenCode determine what Jet can actually control.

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
| [Orca](orca.md) | A desktop or headless runtime coordinates workers in Git worktrees. Mobile switches between direct and relayed connections. | Finding a transcript does not grant control. SSH installs a managed host runtime. |

## 2. What Jet can apply

**Keep the Session stable.** One Session identifies a coding tool running
under one account on one host, such as `stk@endurance:Codex`. Split Jet's
[saved target](../../../service/src/jet/state.py) into that identity and its
routes. Keep history and drafts keyed by `(session_id, native_thread_id)`.

**Change routes without losing work.** Borrow Orca's practice of verifying
the replacement connection before releasing a working one. Ignore late
events from the old connection. Each Jet client should prefer localhost,
then direct SSH without Jet Server, then its independently configured relays.

**Show who can act.** Jet's [Codex observer](../../../service/src/jet/connectors/codex/adapter.py)
already distinguishes observed and steerable turns. Surface that distinction
as **Running in Codex CLI · View only** or **Needs approval · Run tests**.
Let users inspect blockers and diffs without leaving their current thread.

**Reconcile before retrying.** Carry the [command journal](../../../service/src/jet/runtime.py)
across routes. Check the native inbox, transcript and pending decisions
against the original request ID. Keep unconfirmed sends visible.

**Make parallel work reviewable.** Keep a task's identity across worker
retries. Show the result separately from completion. A worker can finish
its investigation and find failing tests. Put pending decisions beside
the conversation, with the responsible worker, relevant diff and test result.
Flag shared workspaces before concurrent edits. Offer a diff since the last review.

### A practical test for Jet

Start a thread in OpenCode as `stk@atlantis`. From Endurance, send a follow-up
and lose SSH before the acknowledgement. Open Jet locally on Atlantis, answer
an approval there, change relays on Endurance, then restore SSH. Both clients
should converge on one thread, one accepted follow-up and one resolved
decision. Repeat with a separately owned Codex CLI turn and check that Jet
reports the limits of its control. These are proposed tests.

## Evidence and limits

Eight assessments cover 127 public checkouts and public demos in Chrome 01.
Claude Code and Antigravity expose partial source. Grok Build's public Rust
snapshot predates its Cursor integration. For Orca, 69 selected upstream
tests and four additional routing and replay checks passed locally. We did
not run authenticated agents or benchmark models. Jet's scope stays with
Codex and OpenCode.
