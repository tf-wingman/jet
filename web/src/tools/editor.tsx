import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Dialog, ErrorNotice } from "@jet/ui";
import { sessionName, sshApi, type Target } from "../ssh-api";
import { eligible, type Assignment, type Tool } from "./types";
import { readServer, ServerFields } from "./mcp";
import { PluginManifest, readPlugin } from "./plugin";

type Props = {
  item: Assignment;
  busy: boolean;
  error: Error | null;
  close: () => void;
  save: (value?: Assignment) => void;
};

export function Editor({ item, busy, error, close, save }: Props) {
  const [remove, confirm] = useState(false);
  const [kind, setKind] = useState(item.tool.kind);
  const [problem, report] = useState("");
  const adding = !item.tool.name;
  const skill = item.tool.kind === "skill" ? item.tool : undefined;
  const plugin = item.tool.kind === "provider" ? item.tool : undefined;
  const [provider, setProvider] = useState(plugin?.provider ?? "codex");
  const targets = useQuery({
    queryKey: ["ssh", "targets"],
    queryFn: ({ signal }) => sshApi.get<{ items: Target[] }>("targets", signal),
  });
  const sessions =
    targets.data?.items
      .filter(eligible)
      .filter(
        (target) => kind !== "provider" || target.provider === provider,
      ) ?? [];
  const unavailable = targets.data
    ? item.sessions.filter(
        (id) =>
          !targets.data.items.some((t) => eligible(t) && t.session_id === id),
      )
    : [];
  function submit(form: HTMLFormElement) {
    const data = new FormData(form);
    const name = String(data.get("name") || "").trim();
    let tool: Tool = item.tool;
    report("");
    try {
      if (kind === "mcp") tool = readServer(data, name);
      if (kind === "plugin") tool = readPlugin(data);
    } catch (error) {
      report((error as Error).message);
      return;
    }
    if (kind === "skill")
      tool = {
        kind,
        name,
        description: String(data.get("description")).trim(),
        body: String(data.get("body")),
      };
    if (kind === "lane") tool = { kind, name };
    if (kind === "provider")
      tool = {
        kind,
        name,
        provider,
        identifier: String(data.get("identifier")).trim(),
        active: data.get("active") === "on",
      };
    save({ ...item, tool, sessions: data.getAll("session").map(String) });
  }
  return (
    <Dialog
      title={
        adding
          ? "Add tool"
          : remove
            ? "Remove " + item.tool.name + "?"
            : "Edit " + item.tool.name
      }
      close={close}
    >
      {remove ? (
        <>
          <p>
            Remove this tool from Jet and all its assignments? Native provider
            settings will stay intact.
          </p>
          {error && <p role="alert">{error.message}</p>}
          <div className="dialog-actions">
            <button onClick={() => confirm(false)}>Back</button>
            <button
              className="tool-remove"
              disabled={busy}
              onClick={() => save()}
            >
              Confirm removal
            </button>
          </div>
        </>
      ) : (
        <form
          className="tool-editor"
          onSubmit={(event) => {
            event.preventDefault();
            submit(event.currentTarget);
          }}
        >
          {adding && (
            <label>
              Tool type
              <select
                value={kind}
                onChange={(event) =>
                  setKind(event.target.value as Tool["kind"])
                }
              >
                <option value="mcp">MCP server</option>
                <option value="skill">Skill</option>
                <option value="lane">Browser lane</option>
                <option value="provider">Provider plugin</option>
                <option value="plugin">Jet plugin</option>
              </select>
            </label>
          )}
          {kind === "mcp" && <ServerFields tool={item.tool} />}
          {kind === "plugin" && <PluginManifest tool={item.tool} />}
          {kind === "provider" && (
            <>
              <div className="tool-pair">
                <label>
                  Name
                  <input
                    name="name"
                    defaultValue={
                      plugin?.name ||
                      (plugin?.identifier
                        ? (
                            "plugin-" +
                            plugin.identifier
                              .toLowerCase()
                              .replace(/[^a-z0-9_-]+/g, "-")
                          ).slice(0, 48)
                        : "")
                    }
                    required
                    placeholder="review-tools"
                    maxLength={48}
                  />
                </label>
                <label>
                  Provider
                  <select
                    value={provider}
                    onChange={(event) =>
                      setProvider(
                        event.target.value === "codex" ? "codex" : "opencode",
                      )
                    }
                  >
                    <option value="codex">Codex</option>
                    <option value="opencode">OpenCode</option>
                  </select>
                </label>
              </div>
              <label>
                Plugin identifier
                <input
                  name="identifier"
                  key={provider}
                  defaultValue={
                    plugin?.provider === provider ? plugin.identifier : ""
                  }
                  placeholder={
                    provider === "codex"
                      ? "name@marketplace"
                      : "Plugin ID or package"
                  }
                  required
                />
              </label>
              <label>
                Activation
                <select
                  name="active"
                  defaultValue={plugin?.active ? "on" : "off"}
                >
                  <option value="off">Disable in Jet profile</option>
                  <option value="on">Enable in Jet profile</option>
                </select>
                <small>
                  {provider === "codex"
                    ? "Applies to installed plugins when a new Codex thread or a Jet CLI profile starts."
                    : "Applies at startup with the Jet launcher. Use a plugin ID to disable it. Only enable trusted packages, which can run code."}
                </small>
              </label>
            </>
          )}
          {kind === "skill" && (
            <>
              <label>
                Name
                <input
                  name="name"
                  defaultValue={skill?.name}
                  placeholder="review"
                  maxLength={48}
                  required
                />
              </label>
              <label>
                Description
                <input
                  name="description"
                  defaultValue={skill?.description}
                  placeholder="When to use this skill"
                  maxLength={512}
                  required
                />
              </label>
              <label>
                Instructions
                <textarea
                  name="body"
                  defaultValue={skill?.body}
                  rows={6}
                  maxLength={65536}
                  required
                />
              </label>
            </>
          )}
          {kind === "lane" && (
            <label>
              Browser lane
              <select name="name" defaultValue={item.tool.name} required>
                <option value="" disabled>
                  Choose a lane
                </option>
                {Array.from({ length: 9 }, (_, i) => (
                  <option key={i} value={"chrome_0" + (i + 1)}>
                    Chrome 0{i + 1} · {9222 + i}
                  </option>
                ))}
                <option value="chrome_vault">
                  Vault · signed-in profile · 9221
                </option>
                <option value="chrome_isolated">
                  Isolated · temporary profile
                </option>
              </select>
              <small>
                Numbered lanes and Vault use chrome-lane on the session host.
                Only select Vault or Isolated for explicit use.
              </small>
            </label>
          )}
          <fieldset>
            <legend>Assigned sessions</legend>
            <ErrorNotice
              error={targets.error}
              retry={() => targets.refetch()}
            />
            {targets.isPending && <small>Loading sessions…</small>}
            {targets.data && !sessions.length && (
              <small>
                Add a local or SSH session to assign this tool. Paired sessions
                are managed on their host.
              </small>
            )}
            {sessions.map((target) => (
              <label key={target.id}>
                <input
                  type="checkbox"
                  name="session"
                  value={target.session_id}
                  defaultChecked={item.sessions.includes(target.session_id)}
                />
                {sessionName(target)}
              </label>
            ))}
            {unavailable.map((id) => (
              <label key={id}>
                <input
                  type="checkbox"
                  name="session"
                  value={id}
                  defaultChecked
                />
                Unavailable session · {id.slice(0, 8)}
              </label>
            ))}
            {!!unavailable.length && (
              <small>
                Reconnect unavailable sessions or uncheck them before changing
                the definition.
              </small>
            )}
          </fieldset>
          {problem && <p role="alert">{problem}</p>}
          {error && <p role="alert">{error.message}</p>}
          <div className="dialog-actions">
            {!adding && (
              <button
                type="button"
                className="tool-remove"
                onClick={() => confirm(true)}
              >
                Remove
              </button>
            )}
            <button type="button" onClick={close}>
              Cancel
            </button>
            <button className="primary" disabled={busy || !targets.data}>
              Save tool
            </button>
          </div>
        </form>
      )}
    </Dialog>
  );
}
