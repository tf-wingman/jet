# One session, multiple connectors

## Product requirement from the project owner

**Each Jet client automatically connects to every configured session using
the shortest available path and adapts as machines move between networks.**
This is a core selling point of Jet.

**A session is a coding agent running as a particular user on a particular
host.** Sessions are the top-level entries in Jet. Each has a unique ID in
Jet's identity management system, its own native threads and its own set of
configured connectors. The host is an attribute of the session.

### Six independent sessions

| Session | `user@host:agent` | Configured connector types |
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

Each session can use all three connector types together. Each configured
Jet Server provides a separate relay path. Switching paths preserves the
session ID and its threads.

| Connector | Path |
| --- | --- |
| Localhost | Jet client → local coding tool |
| Direct SSH | Jet client → session host over SSH → coding tool, with no Jet Server |
| Jet Server | Jet client → Jet Server → session host over a streaming connection → coding tool |

### Multiple Jet Servers

Users can choose a free public Jet Server operated by the project owner,
self-host one or more Jet Servers, or combine both options for the same
session. A self-hosted setup works independently of the public service.
Localhost and direct SSH work without any relay.

For example, configuring localhost, SSH, two self-hosted Jet Servers and
the public Jet Server gives Session E five paths. Jet still shows one
Session E with one set of threads.

### Automatic routing on Endurance and Atlantis

Configure the same six sessions on both Jet clients. Each client chooses a
route independently for each session, even before the user opens a thread.
The active route belongs to the client and session pair. Two clients can
reach the same session through different connectors at the same time.

1. Use **localhost** for every authorized session on the client's machine,
   including sessions owned by both `stk` and `adjutant`.
2. Otherwise use **direct SSH** whenever it can reach the session.
3. When neither direct path is available, automatically choose a configured
   **Jet Server** that can relay traffic between this client and this session.
   If that path fails, try another available relay. Automatically return to
   a direct path when it becomes available again.

Assume at least one relay remains reachable throughout and SSH works in both
directions at home. In this example, taking Atlantis away breaks SSH in
both directions.

| Event | Jet client | A–D on Endurance | E–F on Atlantis |
| --- | --- | --- | --- |
| Open Jet at home | Endurance | Localhost | SSH |
| Take Atlantis away from home | Endurance | Localhost | Jet Server relay |
| Open Jet on Atlantis while away | Atlantis | Jet Server relay | Localhost |
| Return home and restore SSH | Endurance | Localhost | SSH |
| Return home and restore SSH | Atlantis | SSH | Localhost |

While away, Endurance reaches E and F through the relay even as Atlantis
uses localhost for those same sessions. If SSH works in only one direction,
the client that can reach its destination uses SSH. No user needs to
reconfigure a connector, reopen a thread or create a replacement session.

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

### How a client verifies and switches routes

Verify the session ID and the client's authorization for the owning account
before selecting a connector. For local access across accounts, a host service
could route each request to the correct user's agent while preserving account
boundaries.

Consider only relays explicitly enabled for the session and authorized by
the client. Verify that each relay can reach the intended session. A healthy
server alone does not establish that the session is reachable through it.
Honor the user's relay preferences, then compare end-to-end latency among
equally preferred relays. Show the active server name in the connector list.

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
| Register C locally, connect a second client through SSH and add a relay. Restart the host service and both clients. | All three paths still resolve to the original session ID. Both clients show the same native threads under one session. |
| Reuse an SSH alias for a different account or host. | Jet rejects the mismatched binding. It keeps the original session ID, drafts and history separate from the new destination. |
| Register A through F with all three connector types and add two extra relays to E. | Jet lists six sessions. E has five paths and one thread list. |
| Create a thread in the Codex CLI as `stk` on `endurance`, then another under C in Jet. | Both threads appear in the CLI and under C in Jet. Neither appears under A, B, D, E or F. |
| Start Jet on Endurance as `stk` with local access to both users' sessions. | A through D connect via localhost automatically, including B and D owned by `adjutant`. |
| Take Atlantis away during a turn in E and open Jet there. | Endurance switches E and F to the relay. Atlantis connects to E and F locally. Both clients see the same turn in E. |
| Restore SSH while both clients are running. | Each client switches its remote sessions back to SSH automatically. Local sessions stay local, the selected thread and draft survive, and no events appear twice. |
| A route fails just after the user sends a prompt. | Jet reconciles the send with the provider before offering a retry. The prompt runs at most once automatically. |
| Endurance loses its active relay to E during a turn while SSH is unavailable. | It switches to another authorized relay for E without duplicating the turn. Atlantis stays on localhost. |
| Only self-hosted relays are configured and all fail. | Jet never contacts the public service. Localhost and SSH remain usable. If all routes fail, Jet shows the session offline and keeps the selection and draft. |
| Codex and OpenCode return identical thread IDs on the same account and host. | Jet keeps their histories and drafts separate. |

### Decisions for human review

- Who issues and verifies session IDs, and how should identity survive a host
  reinstall or change of ownership?
- Can one account run two independently registered instances of the same tool
  on one host? How should users distinguish them?
- How should a user grant and revoke local access to sessions owned by
  another account on the same host?
- How should users rank relays or reserve a relay for fallback only?
- What data may each relay operator see or retain, and how does revoking
  a device affect active streams across independently operated servers?
