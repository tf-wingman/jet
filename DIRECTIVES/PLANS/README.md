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

## Starting point

| Component | Status |
| --- | --- |
| Desktop, terminal CLI/TUI and web app | Available |
| Per-user Jet service and Codex/OpenCode adapters | Available |
| Localhost and direct SSH | Available as separately saved connections |
| Stable session identity and automatic switching across connectors | To design |
| Jet Server for remote control and streaming | To build |
| Mobile clients for iOS and Android | To build |

## AI proposal · Pending human review

The milestones, priorities and implementation choices below are AI suggestions
for human review. No delivery dates or implementation commitments are implied.

Start by making a single session dependable across devices. Then let users
assign work across sessions, observe progress and intervene when needed.
Introduce coordinated teams only where they improve verified outcomes.
Defer generic agent protocol integrations and third-party adapter SDKs
until the project reopens provider expansion.

### Proposed milestones

| Milestone | What a user should be able to do |
| --- | --- |
| 1. Session continuity | Reach the same session locally or over SSH, switch routes without duplicate threads and see work started in a provider CLI. |
| 2. Managing work | See all sessions, assign tasks, handle approvals, inspect changes and resume work after closing a client. |
| 3. Remote control | Pair a phone and follow a live turn as Jet switches between configured relays and returns to a direct route automatically. |
| 4. Parallel tasks | Run independent tasks in isolated worktrees, track dependencies and detect conflicting changes before integration. |
| 5. Coordinated teams | Delegate subtasks, share selected context, verify the combined change and send it to a human for merge approval. |
| 6. Scheduled work | Trigger bounded jobs from issues or schedules, including recurring maintenance, with a visible history and a stop control. |

### Proposed component priorities

P0 covers the foundations for managing work. P1 extends them to more devices
and coordinated tasks. P2 covers experiments that need evidence of value.

| Area | P0 | P1 | P2 |
| --- | --- | --- | --- |
| Session service | Session registry, capabilities, health, route selection, durable event history and reconnect recovery | Cross-device state sync and recovery after host restarts | |
| Remote access | Jet Server stream protocol, per-session relay configuration, pairing, authorization and device revocation | Automatic relay selection and failover, outbound tunnels for hosts behind NAT, mobile clients and push notifications | |
| Client infrastructure | Shared API and client library, provider contract tests and route-switching tests | Shared design components, release updates, diagnostics and operator documentation | |
| Operations | Session dashboard with threads and connectors per session, inbox for approvals, blockers, failures and completions, background task queue with assignment and priority | Scheduler, issue triggers, role templates, retry controls and usage reports for tokens, cost and duration | |
| Context | Context usage, quick questions via `/btw`, side conversations via `/side` and independent branches via `/fork` | Selective handoff, project memory, cross-host search, artifacts and checkpoints | Semantic search |
| Workspace | Git diffs and worktree management alongside file previews | File explorer, terminal, pull request review, build and test results, container isolation | Browser preview and inspection |
| Coordination | Task ownership, permissions and concurrency limits | Dependency graph, delegation, worker messages, structured results, conflict detection and independent verification | Dynamic team size, cost-aware model selection and a live team view |

### How to evaluate coordinated agents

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
2. Agree on the first release boundary, especially how early to deliver the
   server stream and mobile controls.
3. Decide which actions can proceed unattended and which require a human
   decision. Define the minimum evidence for accepting a multi-agent result.
