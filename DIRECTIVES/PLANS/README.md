# Jet product plan

## Direction from the project owner

**[One session, multiple connectors](agent-sessions.md)** is the central
product requirement. The top-level item in Jet is a session, a coding agent
running as a specific user on a host. Each session has a stable ID, its own
threads and multiple configured connectors. Threads created in Jet and in
the native coding tool appear together under that session.

Each client automatically connects to every configured session, preferring
localhost, then direct SSH, then an available Jet Server relay. A session
can use the project's free public relay, one or more self-hosted relays,
or a combination. Clients independently switch paths as reachability changes.
See [multiple Jet Servers](agent-sessions.md#multiple-jet-servers) and the
[Endurance and Atlantis example](agent-sessions.md#automatic-routing-on-endurance-and-atlantis).

- Keep **Codex and OpenCode** as the only supported coding tools.
- Defer **all** additional coding agents, including Claude Code, Antigravity
  and Grok Build. Keep provider adapters modular.
- Leave the VS Code extension out of scope.

### Required now

- **Session identity management.** Give each session one persistent, unique
  ID shared by all clients and connectors. Adding, replacing or removing a
  route must preserve the session ID and the session's native threads.
- **Three connector types.** Support localhost, direct SSH and streaming
  through Jet Server in the desktop, web and terminal clients. Include
  automatic selection, failover between configured relays and return to
  a shorter route when available.
- **Jet Server.** Support both public and independently self-hosted servers.
  Localhost and SSH must work even if every relay is offline.
- **Everyday coding.** Include `/btw` for a side question, `/fork` for a
  separate conversation and an integrated terminal and browser.
- **Jet Tools.** Manage MCP servers, skills, browser lanes and plugin
  assignments centrally. Keep native sessions independent and leave existing
  Codex and OpenCode settings intact.

Leave mobile clients and Jet-managed agent coordination outside this phase.

## Implementation status

| Component | Status |
| --- | --- |
| Desktop, terminal CLI/TUI and web app | Available |
| Per-user Jet service and Codex/OpenCode adapters | Available |
| Stable session identity and native thread discovery | Available for Codex and OpenCode |
| Localhost and direct SSH | Available independently of Jet Server |
| Automatic routing | Paired sessions prefer localhost, then SSH, then configured relays in order |
| Jet Server | Self-hostable relay available. No public relay is configured by default. |
| Everyday coding | `/btw`, `/fork`, `/compact`, context usage and read-only Git review are available in all three clients |
| [Tools library](../../README.md#manage-tools-across-sessions) | Available on desktop and web. Assign MCP servers and skills to selected sessions and sync over local or direct SSH connections. |
| Browser lanes | Shared Chrome lanes with tab claims, usage checks and an isolated Chromium option are available on supported hosts. |
| MCP gateway and credentials | Command and Streamable HTTP servers support per-session credential bindings and provider approval settings. |
| Provider configuration | Read-only discovery and plugin activation overrides are available. OpenCode plugin changes require the Jet launcher. |
| Jet plugins | Version 1 manifests can bundle MCP servers, skills and lanes. |
| [Integrated terminal](../../README.md#terminal-and-browser) | Available in desktop and web conversations with local or direct SSH access. |
| Integrated browser | Desktop has a private WebKit session. Web has an isolated preview and an external link for sites that block embedding. |
| Mobile clients for iOS and Android | Deferred |

See the [setup guide](../../README.md#reach-one-session-over-several-connections)
for pairing, sharing access and self-hosting.

## AI proposal · Pending human review

The milestones, priorities and implementation choices below are AI suggestions
for human review. No delivery dates or implementation commitments are implied.

The first milestone covers the complete connection path for a single session.
A client should be able to change how it reaches a running agent without
changing which agent owns the work.

### Proposed milestones

| Milestone | What a user should be able to do |
| --- | --- |
| 1. Session continuity and remote control | Register a session once, connect from another client, lose SSH during a turn, continue via Jet Server and return to SSH automatically. Opening Jet on the host uses localhost when authorized. |
| 2. Everyday coding | Find threads created in Jet or a native CLI, follow work, handle approvals, inspect changes, ask a side question and fork a conversation. |

Both milestones are in the immediate scope. The [connection scenarios](agent-sessions.md#acceptance-scenarios)
describe how to verify the first one.

### Proposed component priorities

In the [41-feature comparison](../AUDITS/coding-agents/feature-matrix.md),
the immediate connection work covers items **2, 4, 5, 7 and 8**. Extend the
existing synchronization, thread discovery and dashboard in **9–11** to
follow the same session across all three connector types.

| Area | Immediate work | Outside this phase |
| --- | --- | --- |
| Identity | Register and verify a persistent session ID. Bind connectors to it, migrate existing connections and keep each account's threads separate. | Cross-agent conversation handoff. |
| Connections | Check the three connector types per session, show the active path and recover pending sends and approvals after a switch. | Third-party adapter SDKs and new coding tools. |
| Jet Server | Provide a runnable self-hosted relay, streaming, client pairing, authorization, revocation and setup instructions. Test with multiple independent relays. | Large-scale fleet administration and deployment automation. |
| Clients | Share the service API, test both adapters and show native threads, current activity and pending decisions. | Mobile, push notifications, independent release pipelines and automatic updates. |
| Coding | Show context usage, offer `/btw`, `/fork` and native `/compact`, review Git changes, run a shell and preview sites. | A full IDE and worktree automation. |
| Agent configuration | Expose model and reasoning settings. Support Jet-managed tools and optional native CLI profiles. | Agent memory and provider account administration. |
| Orchestration | Let users choose a thread and interact with its owning agent directly. | Job queues, schedules, worker assignment, task dependencies, inter-agent messages, conflict detection, automated verification and workload distribution. |

**Secondary work for this phase** includes an approval inbox, thread search,
file browsing, artifact previews, usage displays, diagnostics
and continuous integration. None of these is a prerequisite for connecting
to the same session through all three routes.

### Future research on coordinated agents

Keep one agent as the default. A user could ask Jet to split a feature into
a backend change for Codex and a UI change for OpenCode. Both workers receive
the agreed API contract and their own worktrees. Each returns a diff, test
results and unresolved questions. Jet checks for conflicts, runs the combined
build and acceptance tests, and presents an independent review for human
approval before merge.

Share the task specification, decisions and selected artifacts. Keep thread
history private unless the user explicitly shares it. Let users choose models,
limit permissions, cap parallel workers and spending, and stop the whole job.

Compare the team with one agent on equivalent tasks. Track time to a verified
change, acceptance-test success, total cost, conflicts and human interventions.
Use those results to decide where parallel execution is worth offering.

### Review before implementation

1. Resolve the [session identity and routing decisions](agent-sessions.md#decisions-for-human-review).
2. Specify how existing connection IDs and drafts map to a verified session
   when multiple saved connections reach the same agent.
3. Define what each client can observe, steer and approve after a route change
   when a separate native CLI owns the running turn.
