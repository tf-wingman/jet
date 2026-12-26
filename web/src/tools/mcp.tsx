import { useState } from "react";
import { nameProblem, type Tool } from "./types";

type Server = Extract<Tool, { kind: "mcp" }>;

export function readServer(data: FormData, name: string): Server {
  const local = data.get("transport") === "stdio";
  const lines = (field: string) =>
    String(data.get(field) ?? "")
      .split("\n")
      .filter(Boolean);
  const env: Record<string, string> = Object.create(null);
  for (const line of lines("bindings")) {
    const [key, credential, extra] = line
      .split("=")
      .map((value) => value.trim());
    if (
      !/^[A-Za-z_][A-Za-z0-9_]*$/.test(key) ||
      !credential ||
      extra !== undefined ||
      key in env
    )
      throw new Error(
        "Use one VARIABLE=credential binding per line with a unique variable.",
      );
    const invalid = nameProblem(credential, "Credential name");
    if (invalid) throw new Error(invalid);
    env[key] = credential;
  }
  const token = String(data.get("token") ?? "").trim() || null;
  const invalid = token && nameProblem(token, "Credential name");
  if (invalid) throw new Error(invalid);
  return {
    kind: "mcp",
    name,
    argv: local ? [String(data.get("command")).trim(), ...lines("args")] : [],
    url: local ? "" : String(data.get("url")).trim(),
    env,
    token,
    approval: data.get("approval") === "allow" ? "allow" : "ask",
  };
}

export function ServerFields({ tool }: { tool: Tool }) {
  const server = tool.kind === "mcp" ? tool : undefined;
  const [transport, setTransport] = useState(server?.url ? "http" : "stdio");
  return (
    <>
      <div className="tool-pair">
        <label>
          Name
          <input
            name="name"
            defaultValue={server?.name}
            placeholder="docs"
            maxLength={48}
            required
          />
        </label>
        <label>
          Transport
          <select
            name="transport"
            value={transport}
            onChange={(event) => setTransport(event.target.value)}
          >
            <option value="stdio">Local command</option>
            <option value="http">Streamable HTTP</option>
          </select>
        </label>
      </div>
      {transport === "stdio" ? (
        <>
          <label>
            Executable
            <input
              name="command"
              defaultValue={server?.argv[0]}
              placeholder="npx"
              required
            />
            <small>
              Runs on each assigned host. Only add commands you trust.
            </small>
          </label>
          <label>
            Arguments
            <textarea
              name="args"
              rows={3}
              defaultValue={server?.argv.slice(1).join("\n")}
              placeholder="One argument per line"
            />
          </label>
          <label>
            Credential bindings
            <textarea
              name="bindings"
              rows={2}
              defaultValue={Object.entries(server?.env ?? {})
                .map(([key, value]) => key + "=" + value)
                .join("\n")}
              placeholder="API_KEY=docs-key"
            />
            <small>
              Use credential names only. Add secret values under Sessions.
            </small>
          </label>
        </>
      ) : (
        <>
          <label>
            Endpoint
            <input
              type="url"
              name="url"
              defaultValue={server?.url}
              placeholder="https://example.org/mcp"
              required
            />
          </label>
          <label>
            Bearer credential
            <input
              name="token"
              defaultValue={server?.token ?? ""}
              placeholder="Optional credential name"
              autoComplete="off"
            />
            <small>
              Enter a credential name here. Save the secret separately under
              Sessions.
            </small>
          </label>
        </>
      )}
      <label>
        Tool calls
        <select name="approval" defaultValue={server?.approval ?? "ask"}>
          <option value="ask">Ask for approval</option>
          <option value="allow">Allow without prompting</option>
        </select>
      </label>
    </>
  );
}
