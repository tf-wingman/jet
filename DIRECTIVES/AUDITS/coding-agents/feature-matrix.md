# Jet's 41 proposed capabilities compared with four coding agents

25 December 2026 · AI research for human review · [Ecosystem assessments](README.md)

**The clearest gap is automatic routing.** All four products can reach remote
work. None of the reviewed desktop, web or CLI clients documented keeping one
Session selected while automatically switching between localhost, direct SSH
and independently configured relays, then returning to a shorter route.

A Jet **Session** represents one coding tool running under one account on one
host, such as `stk@endurance:OpenCode`. It owns many native threads. A client
can reach that same Session over several connectors. The numbers below match
the original proposal, including features that remain undecided.

| Mark | Meaning |
| --- | --- |
| ✓ | A first-party feature or public implementation covers the capability on at least one non-mobile surface. |
| β | The capability exists in preview, behind a feature flag or as an experiment. |
| ◐ | A narrower feature, a manual step or a companion integration covers part of the row. |
| — | No matching first-party capability verified in the reviewed material. |
| ? | The relevant internal implementation is undisclosed. |

The ratings compare capabilities, without assuming every plan or client includes
them. An entry can be partial even in preview. The notes give the reason.
This is a source and documentation review. It does not measure reliability.

## Jet implementation status

The Jet column reflects the code at `11bc7fc`. The other four columns
retain the original research ratings. The 41 rows include ideas outside
Jet's immediate scope. [Routing tests](../../../service/tests/test_sharing.py)
cover failover and recovery in isolated environments. Testing across
physical machines on separate networks remains open.

| Jet status | Meaning | Count |
| :---: | --- | ---: |
| 🟢 | Implemented in Jet | 14 |
| 🟡 | Partially implemented | 14 |
| ⚪ | No Jet implementation | 11 |
| 🔵 | Managed by the underlying coding tool | 2 |

**19** includes an [interactive shell](../../../README.md#terminal-and-browser)
in desktop and web conversations over local or direct SSH connections.
**35** includes [Jet Tools](../../../service/src/jet/tools/README.md) for MCP
servers, credentials, browser lanes, skills, native plugin overrides and
Jet plugin manifests. Provider configuration files stay intact.

### What partial support covers

- **6, 10** — The [web API](../../../service/src/jet/server.py) and
  [native API](../../../service/src/jet/native.py) share a runtime and use
  separate v1 routes. Jet discovers native threads. Activity for independent
  Codex CLI processes can be approximate and control stays with that CLI.
- **12, 13, 17** — [Session lists](../../../web/src/sessions.tsx) show
  running threads and pending decisions. Approvals live inside each thread.
  Background turns can continue when a client closes. Search covers session
  and thread details, including titles and workspaces. A unified inbox,
  task manager and full-text message search remain open.
- **20, 21, 23** — Jet [previews files and reviews Git changes](../../../README.md#work-in-a-thread)
  and shows [command output and exit codes](../../../service/src/jet/work.py).
  File editing, worktree management, dedicated build and test controls and
  pull request review remain open. Static HTML previews do not count as
  interactive artifacts in **18**.
- **22** — Desktop embeds a private WebKit browser. The web app offers an
  isolated preview for sites that allow embedding. Selecting elements and
  sending visual feedback from these panes to an agent remain open.
- **25, 27** — Users can start independent turns concurrently and send
  prompts directly to remote sessions. Jet leaves coordination and
  agent-to-agent delegation outside this phase.
- **36, 39, 40** — The repository includes automated tests, route indicators,
  connection errors and a [self-hosted relay](../../../service/src/jet/relay.py)
  with a health endpoint. It lacks a CI/CD pipeline, detailed route
  diagnostics and Docker packaging.

## P0 · Core architecture

| # | Capability | Codex | Claude Code | OpenCode | Antigravity | Jet status |
| ---: | --- | --- | --- | --- | --- | :---: |
| 1 | Monorepo for clients, services and libraries | ◐ CLI, engine, app-server, SDKs | ? | ✓ Clients, server, shared packages | ? | 🟢 |
| 2 | Persistent Session ID for `user@host:agent` | ◐ Enrolled host | ◐ Trusted device | ◐ Machine identity | ◐ Registered computer | 🟢 |
| 3 | Coding-tool adapters independent of transport | — | ◐ Codex plugin | ◐ Local Claude Agent provider | — | 🟢 |
| 4 | Local, SSH and relayed connections | ✓ Desktop and remote control | ✓ Desktop and Remote Control | ✓ SSH forwarding and OpenTunnel | ✓ SSH, Hub and Remote Control | 🟢 |
| 5 | Automatic route selection, failover and return | — | — | — | — | 🟢 |
| 6 | Shared versioned client protocol | ✓ App-server v2 | ◐ SDK control protocol | ✓ Protocol package, OpenAPI and SDK | ◐ ACP and SDK interfaces | 🟡 |
| 7 | Open-source, self-hostable streaming relay | — | — | ✓ OpenTunnel | — | 🟢 |
| 8 | Device pairing, authorization and revocation | ✓ Trusted hosts and devices | ✓ Trusted Devices | ◐ Pairing, password rotation revokes all sessions | ◐ Account access and host disconnect | 🟢 |
| 9 | Live events, recovery and duplicate protection | ✓ Stream acknowledgements and replay | ◐ Reconnect and resync | ✓ Prompt receipts and reconciliation | ◐ Reconnect and SDK event tracking | 🟢 |
| 10 | Discovery and live state of native CLI threads | ◐ Depends on owning server | ◐ Managed sessions | ✓ Within shared service | ◐ Shared server, standalone limits | 🟡 |

A device identity in **2** is only one part of a Jet Session. A model selector
alone earns no credit for **3**. A manual SSH tunnel counts as access in **4**.
Retrying that same tunnel does not satisfy **5**. OpenTunnel meets **7** as a
separate open-source relay. OpenCode documents one tunnel on one relay per device.

For **9–10**, the checkmarks apply inside the owning service. Codex can replay
outstanding requests, but a second process reading the transcript can misreport
an active turn. OpenCode clients attached to the common service see the same
sessions. Private servers have separate live state. Neither result guarantees
exactly-once execution across independent servers.

## P1 · Coding experience

| # | Capability | Codex | Claude Code | OpenCode | Antigravity | Jet status |
| ---: | --- | --- | --- | --- | --- | :---: |
| 11 | Session dashboard and connection management | ✓ Agent overview and hosts | ✓ Sessions and environments | ✓ Servers and sessions | ✓ Agent View and environments | 🟢 |
| 12 | Unified activity and approval inbox | ✓ Pending approvals across threads | β Agent view | ✓ Inbox grouped by status | ✓ Needs-you filter and inline approvals | 🟡 |
| 13 | Background task management | ✓ | ✓ | ✓ | ✓ | 🟡 |
| 14 | Context usage and management | ✓ | ✓ | ✓ | ✓ | 🟢 |
| 15 | Side questions and conversation forks | ✓ `/btw`, `/side`, `/fork` | ✓ `/btw`, `/branch` | ✓ `/btw`, fork | ✓ `/btw`, `/fork` | 🟢 |
| 16 | Conversation handoff between coding tools | ◐ Import recent chats | ◐ Codex transfer plugin | ◐ Claude Agent history sync | — | ⚪ |
| 17 | Search across sessions | ✓ Chat search | ✓ Session picker | ✓ Cross-server search | ✓ Full-text Agent View | 🟡 |
| 18 | Interactive HTML artifacts | ✓ Interactive file preview | ✓ Published interactive pages | β HTML apps and browser preview | ✓ Inline and side-panel widgets | ⚪ |
| 19 | Integrated terminal | ✓ | ✓ | ✓ | ✓ | 🟢 |
| 20 | File explorer and editor | ◐ Preview and annotation | ✓ File editor | ◐ Tree and file viewer | ✓ Editor and files | 🟡 |
| 21 | Git integration, diffs and worktrees | ✓ | ✓ | ✓ | ✓ | 🟡 |
| 22 | Embedded browser and visual feedback | ✓ | ✓ | ✓ | ✓ | 🟡 |
| 23 | Build, test and pull request review | ✓ | ✓ | ✓ | ✓ | 🟡 |
| 24 | Account management and usage tracking | ✓ | ✓ | ✓ | ✓ | 🔵 |

For **12**, OpenCode's Inbox groups approvals, questions, active work and
completed sessions across servers. The active server supplies live state.
Other servers can show their last saved state.

**15** compares behavior. A one-off side question can be read-only and a fork
can be persistent. **16** is stricter. The Codex importer and OpenAI's Claude
Code plugin create a continuable conversation from prior turns. OpenCode can
synchronize missed history with its local Claude Agent provider. None of these
examples transfers control of a running tool call between arbitrary engines.

For **18**, Antigravity renders a sandboxed widget directly in the answer.
Codex can preview generated HTML files where enabled. Claude Code publishes
interactive pages to Claude. OpenCode's experimental artifact service can serve
an HTML app. Its ordinary file viewer deliberately disables scripts.
**20** counts a user-editable code pane. **23** counts running project commands
and reviewing PRs, including through a supported integration.

## P2 · Agent orchestration

| # | Capability | Codex | Claude Code | OpenCode | Antigravity | Jet status |
| ---: | --- | --- | --- | --- | --- | :---: |
| 25 | Parallel agents | ✓ | ✓ | ✓ | ✓ | 🟡 |
| 26 | Coordinator and worker agents | ✓ Subagents | ✓ Subagents | ✓ Parent and child sessions | ✓ Subagents | ⚪ |
| 27 | Cross-host task delegation | ◐ Remote and cloud tasks | ◐ Projects can use cloud or a computer | ◐ Remote files and commands | ◐ Hosted Remote Agents | 🟡 |
| 28 | Task dependencies and shared task boards | ◐ Message board | β Shared tasks with blockers | — | ◐ Swarm board and milestones | ⚪ |
| 29 | Agent-to-agent communication | ✓ Messages and boards | β Teammate messages | ◐ Parent and child reports | β Swarm mentions | ⚪ |
| 30 | Workspace isolation and conflict detection | ◐ Worktrees | ◐ Worktrees | ◐ Worktrees | ◐ Worktrees | ⚪ |
| 31 | Independent verification and review | ✓ Review agents | ✓ Review agents | ✓ Goal judge and review | ✓ Verifier and review roles | ⚪ |
| 32 | Intelligent workload distribution | ◐ Specialist selection | ◐ Workers claim ready tasks | ◐ Specialist selection | ◐ Coordinator and stall monitor | ⚪ |
| 33 | Persistent memory | ✓ Memories | ✓ Auto memory | β Shared home memory | ◐ `/learn` saves rules | 🔵 |
| 34 | Scheduled tasks and automations | ✓ Automations | ✓ Scheduled tasks | ✓ Automations | ✓ Automations and schedules | ⚪ |
| 35 | MCP and plugins | ✓ | ✓ | ✓ | ✓ | 🟢 |

**27** asks whether an agent can assign a job to a specific independent
Session on another host. Opening a remote workspace or running one command
there provides only part of that workflow. For **28**, Claude Code documents
dependencies that prevent a teammate claiming a blocked task. A message board
alone cannot enforce that rule. For **30**, worktrees separate changes.
I found no general guarantee of early warnings when two agents edit overlapping
code across worktrees. For **32**, I found task assignment and specialization,
with no verified scheduler balancing agent availability, capacity and queues
across a user's machines.

## P3 · Distribution and operations

| # | Capability | Codex | Claude Code | OpenCode | Antigravity | Jet status |
| ---: | --- | --- | --- | --- | --- | :---: |
| 36 | Automated tests and CI/CD for the product | ✓ Public CI and releases | ? Core pipeline | ✓ Public CI and releases | ? Core pipeline | 🟡 |
| 37 | Independent component releases | ✓ CLI and SDKs | ✓ CLI and SDKs | ◐ Main CLI and desktop ship together | ✓ CLI, app and SDK | ⚪ |
| 38 | Automatic updates | ✓ | ✓ | ✓ | ✓ | ⚪ |
| 39 | Diagnostics and observability | ✓ | ✓ | ✓ | ✓ | 🟡 |
| 40 | Docker and self-hosted deployment | ◐ Local server and reference image | ◐ Dev container | ✓ Docker server and self-hosted relay | ◐ Self-run Hub | 🟡 |
| 41 | Documentation | ✓ | ✓ | ✓ | ✓ | 🟢 |

**36** concerns the product's own build and test pipeline. Running a coding
agent inside a user's CI belongs under **23**. **37** looks for independently
shipped components. **38** requires at least one automatically updated client.
**40** distinguishes a container for running a CLI from a deployable server
for remote clients.

## Evidence

The [checkout inventory](sources.tsv) pins the public code. The linked
assessments trace live state and ownership. The extra references below cover
the distinctions that affect this matrix.

### [Codex](codex.md)

- **1–10, 12** — https://learn.chatgpt.com/docs/app-server
- **2, 4, 8** — https://learn.chatgpt.com/docs/remote-connections
- **12, 15, 28–29, 36–37** — https://github.com/openai/codex/tree/f8cc658d4616a071489aa0d2d67a04b57cb20412
- **16** — https://learn.chatgpt.com/docs/import
- **18, 20** — https://learn.chatgpt.com/docs/artifacts-viewer
- **25–26, 31–32** — https://learn.chatgpt.com/docs/agent-configuration/subagents
- **33** — https://learn.chatgpt.com/docs/customization/memories
- **34** — https://learn.chatgpt.com/docs/automations
- **40** — https://github.com/openai/codex-universal

### [Claude Code](claude-code.md)

- **3, 16** — https://github.com/openai/codex-plugin-cc/tree/db52e28f4d9ded852ab3942cea316258ae4ef346
- **4, 8–10** — https://code.claude.com/docs/en/remote-control
- **11–13** — https://code.claude.com/docs/en/agent-view
- **18** — https://code.claude.com/docs/en/artifacts
- **19–24, 30, 34** — https://code.claude.com/docs/en/desktop
- **25–27** — https://code.claude.com/docs/en/claude-projects
- **28–32** — https://code.claude.com/docs/en/agent-teams
- **15, 17, 33–40** — https://github.com/anthropics/claude-code/tree/49394378c5431239292cd9091db22e319cd18b45

### [OpenCode](opencode.md)

- **1–10, 15, 18–23, 27, 31, 33–39** — https://github.com/anomalyco/opencode/tree/990ce89a6a615c017e76714a9612e4e5ae9bcf53/packages
- **3, 16** — https://opencode.ai/docs/providers/
- **4, 7–8, 40** — https://opencode.ai/docs/cli/web/
- **7** — https://github.com/anomalyco/opentunnel/tree/2a550bf14c1f60ba41fe0ff484d8e3bceb42c5e5
- **11–12** — https://github.com/anomalyco/opencode/blob/990ce89a6a615c017e76714a9612e4e5ae9bcf53/packages/desktop/apps/desktop/src/session/inbox/model.rs
- **16, 22** — https://opencode.ai/changelog/v2.4.0
- **17** — https://github.com/anomalyco/opencode/tree/990ce89a6a615c017e76714a9612e4e5ae9bcf53/packages/desktop/features/switcher/src
- **18, 27, 33** — https://github.com/anomalyco/opencode/blob/990ce89a6a615c017e76714a9612e4e5ae9bcf53/packages/schema/src/config/flag.ts
- **25–26, 29** — https://opencode.ai/docs/agents/
- **37** — https://github.com/anomalyco/opencode/blob/990ce89a6a615c017e76714a9612e4e5ae9bcf53/packages/desktop/docs/releasing.md

### [Antigravity](antigravity.md)

- **2, 4, 8–9** — https://antigravity.google/docs/remote-control/
- **4, 10, 40** — https://antigravity.google/docs/ssh/
- **10–13, 17** — https://antigravity.google/docs/cli/agent-view/
- **15** — https://antigravity.google/docs/slash-commands/
- **18** — https://antigravity.google/docs/commands/generative-ui/
- **19–23** — https://antigravity.google/docs/side-panel/
- **27** — https://antigravity.google/docs/remote-agents/
- **25–32** — https://antigravity.google/docs/swarm/
- **33** — https://antigravity.google/docs/commands/learn/
- **34** — https://antigravity.google/docs/commands/automation/
- **37–39** — https://github.com/google-antigravity/antigravity-cli/tree/d7c413c43d8e5c2f995c7e4181aa473fb46fc652
