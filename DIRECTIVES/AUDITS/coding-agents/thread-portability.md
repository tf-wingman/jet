# Continuing a thread on another host

1 January 2027 · Feasibility study for Jet

**Yes, at a completed turn.** Jet could stream activity, save a checkpoint and
let another machine handle the next prompt. The strongest recovery uses the
same tool and a compatible account, model and workspace. Switching tools can
carry the conversation and evidence into a new thread. Neither server exposes
a portable snapshot of a running agent.

Start with **Continue on another host** as an explicit copy. Keep the source
readable and link the destination to its checkpoint. Jet's existing route
switching is still the right choice when the original machine can keep working.

## What reached the next model request

I ran Codex CLI 0.180.0 and OpenCode 2.6.7 as separate server processes with
isolated homes, stores and working directories on one Linux host. A loopback
model fixture requested a real file read, then returned a scripted reply. Only
the source workspace contained the file. The test inspected the destination's
outgoing request for distinct markers from the user, file, reply and follow-up.

| Direction | Transfer tested | Observed result |
| --- | --- | --- |
| Codex → Codex | Stop the source, copy the root rollout under the same relative `CODEX_HOME/sessions` path, start a fresh server and call `thread/resume` with the original ID and destination `cwd`. | Same ID, prior messages and paired command call and output. No source SQLite database was copied. |
| OpenCode → OpenCode | Export on A, import into a clean store on B with a new `location.directory`, then prompt the imported session. | Same ID, identical exported messages on reread and a native tool call and result in the next request. A duplicate import returned HTTP 409. |
| OpenCode → Codex | Translate exported user and assistant messages, label the completed read as historical text, call `thread/start` and `thread/inject_items`, restart Codex and resume. | All four markers reached the model. The injected history was absent from `thread/turns/list` before and after the follow-up. Jet needs its own copy for display. |
| Codex → OpenCode | Translate `thread/turns/list` items into an OpenCode import with fresh IDs, destination model and labeled command output. | All four markers reached the model. The command result became text. The destination did not execute the command. |

Three observations shape the design.

- **Forks depend on earlier files.** A Codex fork copied alone failed with
  `missing source rollout`. Including the parent restored both histories.
  Copying ancestors can expose unrelated turns past a fork boundary. Limit
  native copies to authorized histories or fall back to a scoped transcript.
- **An archive can exceed the active context.** After manual compaction both
  tools sent the fixture summary and omitted the earlier tool output and
  assistant reply. Codex also retained the original user prompt in this test.
  Preserve the archive separately from the window used for continuation.
- **The stream can have gaps.** OpenCode emitted live tool and execution events.
  The subsequent log read returned only `log.synced` at sequence 20. A prompt
  queued with `resume: false` was visible in the inbox and absent from the export.

## Where to capture and restore

### Codex

The app-server speaks bidirectional JSON-RPC. Initialize the connection, then
start or resume a thread to receive its events. Record item completions,
turn outcomes and decisions. Use `thread/read`, `thread/turns/list` and the
item APIs to reconcile stored history. Rejoining live work gives best-effort
replay. A separate CLI may still own the turn.

https://learn.chatgpt.com/docs/app-server

The local thread store rebuilds model input from rollout records, including
response items, turn settings and compaction boundaries. Its UI history is a
projection. A native copy needs host access, a stable writer boundary, all
referenced rollout segments and compatible handling of compressed files,
owner-scoped image data and separate attachments. Check account and provider
restrictions. Some UI metadata lives in SQLite. File restore is a
version-sensitive implementation technique with no general import RPC.

For API-only transfers, inject selected Responses items into a fresh thread
and keep the source transcript in Jet. The protocol reserves
`thread/resume.history` and `experimentalRawEvents` for internal use.

For deeper diagnostics I set `CODEX_ROLLOUT_TRACE_ROOT` on the isolated
source process and ran `codex debug trace-reduce` on its bundle. The trace
contained inference and tool calls. Reduction requires the recording binary.
Traces may be partial or truncated and serve a different purpose from resume.

### OpenCode 2.x

The server accepts HTTP requests and streams server-sent events via
`GET /api/event`. Prompt admission precedes execution. The runner reads the
inbox and the projector updates SQLite. The experimental endpoint
`GET /api/experimental/session/{id}/log?after=N&follow=true` supports
cursors, but the default local event bus
disables payload retention. Resubscribe and reconcile after a disconnect.

https://opencode.ai/docs/build/client/

- `GET /api/experimental/session/{id}/export` returns `data.info` and
  `data.messages`. It filters unfinished assistant, shell and compaction
  records. `POST /api/experimental/session/import` accepts those fields at
  the top level alongside `location`. The CLI equivalents are
  `opencode session export` and `opencode session import --directory`.
- Import parents before children. Existing session IDs and conflicting
  message IDs block import. For a return trip to the first host, use a new
  branch with consistently remapped IDs or a fresh store. Never overwrite an
  existing conversation. A 409 warrants a content check before declaring success.
- `GET /api/session/{id}/context` reads active messages. The experimental
  `/api/experimental/session/{id}/context/raw?includePrompt=true` indexes the
  prompt and tools while leaving message bodies to separate reads. A local
  test plugin registered `ctx.session.hook` for `context` and `compaction` and
  captured system instructions, tool definitions and messages at those steps.
  Title and generation requests have separate hooks. Provider-specific state
  and native compaction windows may depend on model and credential identity.

## Proposed Jet handoff

1. **Capture on the host.** Extend the [Codex client](../../../service/src/jet/connectors/codex/client.py)
   and [OpenCode client](../../../service/src/jet/connectors/opencode/client.py)
   before Jet reduces history to display messages. Spool events locally so
   capture survives client disconnects. Deduplicate on native IDs and sequence
   where available. Reconcile completed records at each turn and after gaps.
2. **Seal a checkpoint.** Wait for the owner to confirm idle. Check background
   jobs, children, approvals, undelivered inputs and staged reverts. Recheck
   the source revision after capture. Save the native payload and a portable
   transcript with roles, decisions, tool results, summary, open tasks and
   references to files. Record the Git commit, working directory, staged and
   unstaged changes, required untracked files and tool versions.
3. **Store immutable copies.** Use PostgreSQL for the logical conversation,
   mappings to Jet session and native thread IDs, ordered events, checkpoint
   revisions and ownership. Put encrypted native bundles, diffs and attachments
   in object storage. Commit the manifest only after verifying uploaded
   checksums. Exclude login stores and auth headers. Make detailed tracing
   opt-in and restrict access and retention for raw transcripts, which may
   contain source code, credentials and paths.
4. **Restore and verify.** Check the destination tree, instructions, model,
   tools, MCP servers and access policy. Authenticate locally. Review imported
   permissions and treat historical tool output as data. Prefer native restore
   when compatible. Otherwise supply a bounded summary, recent turns and
   relevant evidence. Verify the destination ID, workspace and history before
   routing the next prompt. Keep a record of any omissions.
5. **Handle failure explicitly.** If A disappears, recover the last verified
   checkpoint and flag later activity as uncertain. Reconcile side effects
   before retrying. A Jet writer lease can fence Jet submissions only. If a
   native CLI can still write on A, treat B as a branch. Never replay approvals
   or automatically rerun a command to recreate its output.

Live terminals, browser and MCP sessions, running subagents, pending decisions,
provider caches and unexposed model state cannot be recreated from these
records. Matching the OS and repository helps with paths and dependencies.
It does not guarantee identical model input or the same next answer.

## Evidence and limits

These source snapshots were reviewed separately from the installed binaries.
Paths start at `codex-rs/` and `packages/`, respectively.

- Codex — `app-server-protocol/src/protocol/v2/thread.rs`,
  `app-server/src/request_processors/{thread_processor,turn_processor}.rs`,
  `thread-store/src/local/{model_context,rollout_lineage,rollout_image_hydration}.rs`,
  `rollout/src/policy.rs` and `rollout-trace/README.md`.
  https://github.com/openai/codex/tree/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs
- OpenCode — `protocol/src/groups/{session,event}.ts`,
  `server/src/handlers/session.ts`, `core/src/bus.ts`,
  `core/src/session/{transfer,history,projector,model-request}.ts`,
  `plugin/src/promise/session.ts` and `server/test/session-import.test.ts`.
  https://github.com/anomalyco/opencode/tree/473cf45d582a5b6b58c54fce11e1543590297ca4/packages

The tests establish what the servers sent to a local model endpoint. They
leave real-account compatibility, two physical hosts, large media, transport
failure and recovery under concurrent writers unverified. Before offering
automatic recovery, repeat with a second host and interrupt a transfer during
a tool call. Check that neither the command nor a queued follow-up runs twice.
