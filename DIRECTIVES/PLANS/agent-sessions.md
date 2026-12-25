# One session, multiple connectors

## Product requirement from the project owner

**A user opens a session once. Jet keeps it connected by the shortest available
path as the user moves between machines and networks.** This is a core selling
point of Jet.

**A session is a coding agent running as a particular user on a particular
host.** Sessions are the top-level entries in Jet. Each has a unique ID in
Jet's identity management system, its own native threads and its own set of
configured connectors. The host is an attribute of the session.

### Six independent sessions

| Session | `user@host:agent` | Configured connectors |
| --- | --- | --- |
| A | `stk@endurance:OpenCode` | Localhost, SSH, Jet Server |
| B | `adjutant@endurance:OpenCode` | Localhost, SSH, Jet Server |
| C | `stk@endurance:Codex` | Localhost, SSH, Jet Server |
| D | `adjutant@endurance:Codex` | Localhost, SSH, Jet Server |
| E | `stk@atlantis:OpenCode` | Localhost, SSH, Jet Server |
| F | `adjutant@atlantis:OpenCode` | Localhost, SSH, Jet Server |

### Threads belong to the session

Users can create a thread under any session in Jet or directly in the native
coding tool. Both entry points share the same collection of threads.

For example, log in to `endurance` as `stk` and start a new thread in the
Codex CLI. Jet must discover it under **Session C** only. Session A runs
OpenCode, and Session D runs Codex as a different user. Conversely, creating
a thread under C in Jet must make it available in Codex for `stk@endurance`.

### Connectors belong to the session

All three connectors can be configured together for each session. Each Jet
client automatically selects the shortest available path to that session.
Switching paths preserves the session ID and its threads.

| Connector | Path |
| --- | --- |
| Localhost | Jet client → local coding tool |
| Direct SSH | Jet client → session host over SSH → coding tool, with no Jet Server |
| Jet Server | Jet client → Jet Server → session host over a streaming connection → coding tool |

## AI proposal · Pending human review

Everything below is a proposed design. The project owner supplied the
requirements above.

### Names and boundaries

Use **Session** in the interface and **Agent Session** in technical documents.
List each session once using `user@host:agent`. Let users expand a session
to browse or create threads and inspect its configured connectors. Mark the
active connector for the current client.

- **Session** identifies the tool, account and host the user wants to reach.
  The display name can change without changing `session_id`.
- **Thread** is one conversation within a session. A Codex thread and an
  OpenCode native session both map to a Jet thread.
- **Connector** is a way for a client to reach a session. A session can have
  several connectors, and each client chooses its own route.
- **Provider adapter** translates a tool's protocol into Jet operations.
  Today's `Connector` interface handles provider behavior. Separate transport
  selection from this interface so both providers can use every route.

### Identity and continuity

1. Register the session once on its host under the owning account. Persist its
   ID across restarts. Local and SSH enrollment must work without Jet Server.
2. Bind each additional connector to the existing ID after verifying the host,
   account and tool instance. Treat hostnames, aliases and ports as addresses.
   Never merge sessions solely because their labels match.
3. Key conversations by `(session_id, native_thread_id)`. Keep drafts, history,
   attachments and settings associated with the same conversation on route
   changes. Store connector credentials separately.
4. During migration, preserve existing target IDs where possible. If two saved
   targets reach the same verified session, retain aliases for old references
   and flag conflicting drafts for the user to resolve.

### How a client chooses a route

Interpret *shortest* as the most direct authorized path. Prefer verified
localhost, then direct SSH, then a Jet Server stream. Use measured latency
to choose between equally direct routes. A client on the same machine under
a different account cannot assume that localhost reaches the right session.

On startup, wake, network change or route failure, check available connectors.
Keep one active route per client and session. If it fails, fall back immediately
to a healthy route. While relayed, keep checking for a shorter route and switch
back after it stays healthy long enough to avoid repeated switches.

On handoff, resume from the last confirmed event where supported. Otherwise,
refresh the thread list, history and turn state from the provider. Ignore late
events from the old route. Check the outcome of pending sends and approvals
before retrying. If the outcome is unknown, show that uncertainty and ask
before resending. Preserve the original client's control of externally owned
turns.

### Acceptance scenarios

| Scenario | Expected result |
| --- | --- |
| Register A through F with all three connectors each. | Jet lists six sessions. Each has its own thread list and three configured connectors. |
| Create a thread in the Codex CLI as `stk` on `endurance`, then another under C in Jet. | Both threads appear in the CLI and under C in Jet. Neither appears under A, B, D, E or F. |
| A desktop running as `stk` on `atlantis` and a laptop on the LAN open Session E. | Both see the same session ID and threads. The desktop uses localhost and the laptop uses SSH. |
| The laptop leaves the LAN during a turn, then returns. | It switches to the server stream, then back to SSH. The same thread stays selected, the draft survives and no events appear twice. |
| A route fails just after the user sends a prompt. | Jet reconciles the send with the provider before offering a retry. The prompt runs at most once automatically. |
| Jet Server is down. | Localhost and SSH remain usable. If all routes fail, Jet shows the session offline and keeps the selection and draft. |
| Codex and OpenCode return identical thread IDs on the same account and host. | Jet keeps their histories and drafts separate. |

### Decisions for human review

- Who issues and verifies session IDs, and how should identity survive a host
  reinstall or change of ownership?
- Can one account run two independently registered instances of the same tool
  on one host? How should users distinguish them?
- Should a faster relayed route ever outrank a healthy direct route?
- What data may Jet Server see or retain, and how does revoking a device
  affect active streams?
