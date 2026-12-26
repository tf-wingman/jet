# Jet Tools

The desktop and web apps edit one library on the computer running the Jet
service. Use **Tools → Library → Add tool**, assign one or more direct
sessions and save. For example, a single skill can serve Codex and OpenCode
on both a laptop and a build host. Each account and provider keeps its own
profile. Leaving all sessions unchecked keeps the entry as a draft.

Choose **Sync changes** to publish pending changes. If a host is offline,
retry when it returns. Successful updates stay in place. For one host,
**Tools → Sessions** checks the files there and **Sync profile** repairs
missing or changed files. Jet checks the account, hostname and stable session
ID before sending data. Paired devices have no tool management access, even
when the current route uses SSH.

## What to assign

Names start with a lowercase letter and can include lowercase letters,
digits, underscores and hyphens. Use at most 48 characters. Names are unique
across the library, including tools inside Jet plugins.

- **MCP server** runs a command on the session host or connects from there
  to a Streamable HTTP endpoint. Enter the executable separately and one
  literal argument per line. A command runs with the account's privileges
  when the provider starts the server. **Ask for approval** controls tool
  calls after startup. Only add trusted commands. Use HTTPS or loopback HTTP
  with no query, fragment or embedded login. **Discover tools → Set up**
  suggests a name for a new entry. Enter the connection details yourself
  to avoid copying secrets from provider commands and URLs.
- **Skill** stores instructions and a short description. Import a `SKILL.md`
  from this device or choose **Sessions → Discover tools → Review** to read
  one skill on a verified host. Review the text before saving a Jet copy.
  The import reads the name, description and body.
  Scripts, references and other files stay on the source machine. Jet writes
  a private `SKILL.md` and offers assigned skills through the `read_skill`
  MCP tool. Ask the agent to read a skill by name.
- **Browser lane** grants access to a Chrome automation profile. Use
  `chrome_isolated` for a temporary profile. Assign `chrome_01` through
  `chrome_09` or `chrome_vault` only when the agent should have access to
  that profile's signed-in sites. Jet joins a shared lane on use, claims
  new tabs, checks ownership before page actions and releases claims on
  exit. Browser-wide operations are restricted on shared lanes. Check
  availability and claim counts under **Sessions → Browser lanes**.
- **Provider plugin** sets an activation override for the selected provider.
  Use **Discover tools** to review the names of configured MCP servers,
  browser lanes, skills and plugins. Choose **Manage** on a supported
  plugin. Local OpenCode scripts are listed for reference. Disabling an
  override lets the provider's own setting take effect again.
- **Jet plugin** groups up to 32 MCP servers, skills and browser lanes under
  one switch. Load JSON, paste it or choose **Use example manifest**. Review
  all commands and permissions before saving. Version 1 supports declarative
  contributions only. This example adds a single review skill.

```json
{
  "kind": "plugin",
  "version": 1,
  "name": "review-kit",
  "description": "Code review",
  "contributes": [
    {
      "kind": "skill",
      "name": "review",
      "description": "Review a change",
      "body": "Read the diff. Identify regressions and recommend targeted tests."
    }
  ]
}
```

## Credentials and files

Enter each secret under **Tools → Sessions → Credentials** on the relevant
account. For a command, a binding such as `API_KEY=docs-key` supplies the
value of `docs-key` as the environment variable `API_KEY`. An HTTP endpoint
can use a named bearer token. Keep secret values out of arguments, URLs,
skills and manifests. A missing credential blocks a Jet turn until you
supply it or disable the assignment.

- Jet stores the library beside `connections.json`, normally in
  `~/.config/jet/tools.json`. Only the assigned definitions, credential
  names and Jet's Python helpers go into a synced profile.
- On the session host, `~/.local/state/jet/tools/<session-id>/` holds the
  profile. Credentials are separate plaintext files with mode `0600` in
  its private `credentials/` directory. The app can list names, replace
  values or delete them. It cannot retrieve saved values through the API.
  Removing an assignment leaves the credential available for other tools.
- Jet never rewrites provider configuration or moves native skills. Existing
  provider tools stay available according to provider settings. Turning off
  a Jet assignment drops it from the profile at the next sync. Restart any
  already running tool process to pick up changed credentials.

## When changes apply

The host needs Python 3.9 or newer for Jet profiles. Reading Codex
`config.toml` during discovery requires Python 3.11 or newer. Browser lanes
use `npx` and Chrome DevTools MCP. Shared lanes require
`/usr/local/bin/chrome-lane` and the configured browser profiles on the
host. Isolated mode uses `/usr/bin/chromium`.

- **Codex** receives overrides on thread creation, fork and resume.
  An already loaded native thread can retain its previous settings. Start
  a new thread for predictable activation. Jet leaves active threads loaded.
- **OpenCode 2.x** registers MCP tools for a Jet turn and removes them
  afterward. The server registers tools by workspace. Names can appear in
  other threads in that workspace during a turn. Jet checks the calling
  session ID on tool calls. OpenCode loads plugin settings at startup, so
  use the launcher for plugin changes.
- **Native CLI** users can copy the command shown in **Tools → Sessions**
  after syncing and run it on the session host. It starts Codex with
  command-line overrides or OpenCode in standalone mode with process-local
  settings. Running either CLI normally continues to use its own settings.
