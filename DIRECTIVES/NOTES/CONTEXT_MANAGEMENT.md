# Context management across Codex and OpenCode hosts

2 January 2027 · Jet engineering note · Based on the 1 January 2027 source review and transfer tests

## Decision

**A second host can continue the conversation at a completed turn.** Both
servers accepted prior context and included it in their next model request.
Using the same coding tool preserved the most information. Switching tools
carried user messages, assistant replies and evidence from completed tools
into a new conversation.

**A lossless transfer of a running agent is out of reach through these
interfaces.** A model request in flight, open terminals, live browser and MCP
connections, running subagents, pending approvals, provider caches and
unexposed model state have no general restore operation. Similar code, OS and
environment reduce the differences between hosts. They cannot guarantee the
same prompt or answer.

The recommended first feature is **Continue on another host**. Copy a verified
checkpoint into a destination session, show what transferred and keep the
source available. This is a proposal. Jet currently switches routes to a tool
that continues running on the original host.

## What the experiments established

The tests ran installed Codex CLI 0.180.0 and OpenCode 2.6.7 in separate
processes on one Linux machine. Each simulated host had its own home, data
store and workspace. A local mock model requested a real file read and
returned a scripted reply. Only the source workspace contained the file.
The destination received a new prompt. The test inspected the outgoing
model request for four distinct markers from the original user, the file,
the assistant reply and the follow-up.

| Transfer | How the destination was prepared | What reached the next request |
| --- | --- | --- |
| Codex → Codex | Stop the source server, copy the root rollout into a clean Codex home and resume by ID with a new working directory. | All four markers, including a native command call and its paired result. The thread kept its ID without copying the source SQLite database. |
| OpenCode → OpenCode | Export the session, import it into a clean store at a new location and prompt the imported ID. | All four markers, including a native tool call and result. The ID and re-exported messages matched the source. |
| OpenCode → Codex | Translate the exported messages into Responses items, inject them into a fresh thread, restart Codex and resume. | All four markers. The file read appeared as labeled historical text. The injected messages were absent from the turn list both before and after the follow-up. |
| Codex → OpenCode | Read the Codex turn items, build an OpenCode transcript with fresh IDs and the destination model, then import it. | All four markers. The command output appeared as labeled historical text. The destination never ran the original command. |

These checks establish that the receiving tool supplied the intended
information to the model endpoint. Model comprehension, answer quality and
real-account compatibility remain untested.

### History, active context and live events can disagree

| Observation | Consequence for Jet |
| --- | --- |
| Codex accepted injected messages and used them after a restart, while `thread/turns/list` omitted them. | Retain the portable transcript for display and provenance. A turn list alone cannot verify all model input. |
| After manual compaction, both tools sent the summary and omitted the earlier tool result and assistant reply. Codex retained the original user prompt in this fixture. OpenCode retained the earlier records in its export. | Store the archive separately from the active model window. Preserve summary boundaries and avoid feeding both the summary and the entire pre-compaction history back into the model. |
| A copied Codex fork failed with `missing source rollout`. Including the parent allowed the next request to use parent and child history. | Resolve every referenced ancestor and fork boundary. A parent file can expose unrelated later turns. Use a scoped transcript if the whole dependency cannot be shared. |
| OpenCode streamed the tool activity live. The subsequent session log contained only `log.synced` at sequence 20. | A cursor can advance without retained event bodies. Reconcile after every interruption and record any remaining gaps. |
| An OpenCode prompt submitted with `resume: false` was in the source inbox and absent from the export and destination inbox. | Track accepted, delivered and outstanding inputs separately. Confirm the fate of a queued request before resubmitting it. |
| A second OpenCode import of the same session returned HTTP 409. | Check the destination identity and contents after an ambiguous import. Repeated import is unsuitable for incremental synchronization. |

## Codex capture and restore

The app-server uses bidirectional JSON-RPC. The probe used stdio.
Initialize the connection with `initialize` and `initialized`. Start a new
thread with `thread/start` or attach to an existing one with `thread/resume`.
`turn/start` submits the next prompt. Notifications report turn and item
lifecycle, text and tool output. The server can also request decisions from
the client.

| Need | Interface or data source | Limit |
| --- | --- | --- |
| Observe live work | Capture item completions, deltas, decisions and `turn/completed` from the owning server. | Rejoining live work has best-effort replay. Another CLI process may own a turn that Jet can only observe. |
| Reconcile saved history | Use `thread/read` for metadata, page `thread/turns/list` and `thread/items/list`, and fetch individual items or images as needed. | These APIs expose a view of persisted records. Some command and MCP event payloads can be truncated. |
| Restore a compatible native thread | Preserve the rollout under its relative path in `$CODEX_HOME/sessions/` and resume by thread ID after staging it on the destination. | This relies on the local storage implementation and host filesystem access. There is no general native thread export/import RPC in the reviewed protocol. |
| Seed a new conversation through the API | Call `thread/start`, then `thread/inject_items` with selected Responses items before the next turn. | Injection appends model context. Jet must account for missing display history and guard against duplicate injection on retries. |
| Inspect deeper execution details | Start the source with `CODEX_ROLLOUT_TRACE_ROOT` set to a private directory. Run `codex debug trace-reduce` on the resulting bundle with the recording executable. | Diagnostic bundles can contain sensitive or truncated payloads. Reduction requires the same binary. The trace is for inspection and cannot resume a process. |

Codex reconstructs model context from stored response items, turn settings,
tool calls and results, compaction records and other rollout metadata.
Paginated history can read a recent suffix starting at a compaction with
replacement history and a window number. Older formats may require full replay.
Compressed segments, fork references, owner-scoped image blobs, separate
attachments and SQLite-backed metadata complicate a file copy. The successful
single-file test covered a plain root thread. Confirm the writer has finished
and validate every dependency before attempting a native transfer.

The protocol marks `thread/resume.history` as unstable and reserved for Codex
Cloud. It describes `thread/start.experimentalRawEvents` as internal. Building
Jet around either field would introduce an avoidable compatibility risk.
The opt-in diagnostic test produced a complete reduced trace containing
inference calls, tool calls and terminal operations.

## OpenCode capture and restore

OpenCode 2.x serves HTTP and server-sent events. A prompt enters an inbox.
The runner delivers it to the agent, and the session projector updates
SQLite. A successful prompt request confirms admission. Jet should wait for
execution to finish and read the settled messages before checkpointing.

| Interface | Purpose and caveats |
| --- | --- |
| `GET /api/event` | Live subscription. Subscribe before capturing the initial state. Reconnect and refresh after a gap or slow-consumer failure. |
| `GET /api/experimental/session/{id}/log?after=N&follow=true` | Per-session log with an exclusive sequence cursor. The default local bus disables historical payload retention. Verify actual replay coverage on each deployment. |
| `GET /api/session/active`, `GET /api/session/{id}/inbox`, `GET /api/session/{id}/message` | Reconcile activity, pending input and delivered messages. Check pending permissions and forms separately. |
| `GET /api/session/{id}/context` | Active messages after the latest applicable compaction boundary. |
| `GET /api/experimental/session/{id}/context/raw?includePrompt=true` | Ordered context index with system and tool text. Message bodies require separate reads. |
| `GET /api/experimental/session/{id}/export` | Returns `data.info` and `data.messages`. Filters unfinished assistant messages and running shell or compaction records. |
| `POST /api/experimental/session/import` | Send `info`, `messages` and the destination `location` as top-level fields. Explicitly set `location.directory` to avoid using the server's working directory. |
| `POST /api/session/{id}/prompt` | Send the follow-up with a stable message ID. Reusing an admitted ID returns the original input. An edited prompt needs a new ID. |

The CLI provides `opencode session export <id>` and
`opencode session import <file> --directory <path>`. Export defaults to raw
data. The optional `--sanitize` flag removes useful message, tool and file
content, which limits the resulting transcript's value for continuation.

Import parents before linked children. Existing session IDs, reused message
IDs and duplicate message IDs within a payload can cause a conflict. On a
return trip to an earlier host, use a clean store or create a branch with
consistently remapped IDs and references. Check media availability separately.
The importer can save carried inline media, while references alone do not
transfer the underlying bytes. Inspect session permissions before import.

A local plugin registered `ctx.session.hook` for `context` and `compaction`.
It observed system instructions, tool definitions and messages in two
primary steps and the manual compaction request. Generation and title
requests have separate hooks. OpenCode builds the destination prompt using
local instructions, available tools, skills and environment. Provider-native
windows, reasoning signatures and other opaque state can depend on model and
credential identity.

## Proposed Jet design

### Keep two representations

Keep a **native checkpoint** for the highest-fidelity same-tool restore and
a **portable transcript** for display, cross-tool transfers and fallback.
Both should identify their source, capture time, version, parent checkpoint
and last verified turn. The transcript should preserve roles, ordering,
decision history, prompt IDs, tool names, call/result pairs, summaries, open
tasks, file references and omissions.

For a tool switch, send the current objective, decisions, unresolved work,
recent turns and relevant evidence within the destination model's context
budget. Label historical output with its source and keep prior instructions
and tool output at their original trust level. Do not replay a tool to
recreate its result or promote imported text to privileged instructions.

### Capture before Jet simplifies history

The [Codex client](../../service/src/jet/connectors/codex/client.py) already
reads thread metadata and pages turns. Its writer checks help identify
external work. The [OpenCode client](../../service/src/jet/connectors/opencode/client.py)
already streams events and reads messages, activity and inbox entries.
Capture the native records before the adapters convert them to display
messages. Reuse the [Jet runtime](../../service/src/jet/runtime.py) command
journal to reconcile uncertain submissions.

A Jet session identifies one tool under one account on one host. Keep that
identity stable across network routes. Give a portable conversation its own
ID and map each branch to a Jet session and native thread ID. Two hosts can
have the same native ID after restore and still diverge.

### Store and verify checkpoints

1. **Collect locally.** Spool events on the source host so a client disconnect
   does not stop capture. Record source event IDs, sequence numbers when
   available and local observation order. Deduplicate retries, retain terminal
   outcomes and reconcile completed records after every turn or stream gap.
2. **Confirm a stable boundary.** Check the owning process, child sessions,
   background jobs, queued items, unresolved decisions and staged reverts.
   Recheck the source revision after capture. If it changed, repeat the
   capture or mark the result incomplete.
3. **Describe the workspace.** Record repository identity, Git commit,
   working directory, staged and unstaged changes, required untracked files,
   attachment checksums, model, tool versions and configuration dependencies.
   Resolve destination paths explicitly. A clean checkout at the same commit
   can still lack the work the conversation describes.
4. **Publish a verified snapshot.** Use PostgreSQL for conversation and branch
   identities, native mappings, ordered events, checkpoint revisions, object
   metadata and writer ownership. Keep encrypted native bundles, attachments
   and workspace patches in object storage. Verify sizes and checksums before
   committing the manifest. Separate append-only history from current state.
5. **Restore into a compatible destination.** Authenticate there, check the
   account, provider, instructions, tools, MCP servers and permissions, then
   restore or translate. Verify the destination ID, workspace and available
   history before routing the next prompt. Show any omissions and the source
   checkpoint. Preserve the original branch.

Exclude authentication headers, credential stores and unrelated home
directory contents. Raw prompts, traces, tool output and diffs can contain
secrets. Make detailed capture opt-in, limit access and retention, and
encrypt transfers and stored data. Check authorization for all referenced
ancestors and attachments.

### Failure and recovery

If the source disappears during a turn, resume from the last verified
checkpoint. Mark later events and outstanding commands as uncertain.
Inspect the destination workspace and external side effects before any retry.
Use an idempotency key for each transfer. If the destination may already have
accepted it, reconcile its contents first. Obtain new approvals on the
destination for any action that requires them.

A writer lease can coordinate Jet clients. An independent native CLI may
still write on the source. Treat the destination as a branch unless Jet can
confirm exclusive ownership. Keep automatic failover out of the first release.

## Verification still needed

- Repeat the four directions on two physical hosts with authorized real
  accounts and representative model providers. Check what the receiving
  model can use and what each native client displays.
- Exercise compressed rollouts, deep forks, child sessions, large attachments,
  missing blobs, differing paths, dirty worktrees and version changes.
- Disconnect during a tool call and after prompt admission. Simulate a lost
  import acknowledgement, a stale writer and a return trip to the first host.
  Verify that commands and queued prompts execute at most once.
- Test backup integrity, access control, retention and deletion before
  enabling persistent capture of real conversations.

The tests covered local capture and restore. They did not deploy a central
database, replicate across a network or implement these features in Jet.

## Evidence and reproduction

The [original feasibility audit](../AUDITS/coding-agents/thread-portability.md)
records the initial review. The source snapshots below were examined
separately from the installed binaries used for the experiments.

**Codex** · `/srv/build/jet-research/repo/codex` · branch `main`

https://github.com/openai/codex/tree/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs

https://learn.chatgpt.com/docs/app-server

Key files under `codex-rs/` include `app-server/README.md`,
`app-server-protocol/src/protocol/v2/thread.rs`,
`app-server/src/request_processors/{thread_processor,turn_processor}.rs`,
`thread-store/src/local/{model_context,rollout_lineage,rollout_image_hydration}.rs`,
`rollout/src/policy.rs` and `rollout-trace/README.md`.

**OpenCode** · `/srv/build/jet-research/repo/opencode` · branch `dev`

https://github.com/anomalyco/opencode/tree/473cf45d582a5b6b58c54fce11e1543590297ca4/packages

https://opencode.ai/docs/build/client/

Key files under `packages/` include `protocol/src/groups/{session,event}.ts`,
`server/src/handlers/session.ts`, `core/src/bus.ts`,
`core/src/session/{transfer,history,projector,model-request}.ts`,
`plugin/src/promise/session.ts` and `server/test/session-import.test.ts`.

The research host retains the local probe and two runs in
`/srv/build/jet-research/checks/`. The first line of `transfer.log` and
`compact.log` identifies each run's directory. It contains the mock endpoint's
request bodies, server events, exports, plugin captures and Codex trace.
The probe and generated evidence live outside the Jet repository.

Run the transfer and compaction probes separately because the translation
test expects an uncompacted source transcript.

```sh
cd /srv/build/jet-research
umask 077
timeout 60 uv run --no-project --managed-python checks/handoff.py codex opencode tools watch cross fork
timeout 60 uv run --no-project --managed-python checks/handoff.py codex opencode tools watch compact
```
