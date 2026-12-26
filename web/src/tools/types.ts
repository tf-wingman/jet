import type { Target } from "../ssh-api";

export type Tool =
  | {
      kind: "mcp";
      name: string;
      argv: string[];
      url: string;
      env: Record<string, string>;
      token: string | null;
      approval: "ask" | "allow";
    }
  | { kind: "skill"; name: string; description: string; body: string }
  | { kind: "lane"; name: string }
  | {
      kind: "provider";
      name: string;
      provider: "codex" | "opencode";
      identifier: string;
      active: boolean;
    }
  | {
      kind: "plugin";
      name: string;
      version: 1;
      description: string;
      contributes: Tool[];
    };

export type Assignment = { tool: Tool; enabled: boolean; sessions: string[] };
export type Library = { version: 1; revision: number; items: Assignment[] };

export function nameProblem(value: string, label: string) {
  if (typeof value === "string" && /^[a-z][a-z0-9_-]{0,47}$/.test(value))
    return "";
  return (
    label +
    " must start with a lowercase letter. Use up to 48 lowercase letters, digits, hyphens or underscores."
  );
}

export const kinds = {
  mcp: "MCP server",
  skill: "Skill",
  lane: "Browser lane",
  provider: "Provider plugin",
  plugin: "Jet plugin",
};

export function eligible(target: Target) {
  return (
    target.direct === true &&
    !!target.session_id &&
    (target.provider === "codex" || target.provider === "opencode")
  );
}
