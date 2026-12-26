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

export const kinds = {
  mcp: "MCP server",
  skill: "Skill",
  lane: "Browser lane",
  provider: "Provider plugin",
  plugin: "Jet plugin",
};

export function eligible(target: Target) {
  return (
    target.transport !== "paired" &&
    !!target.session_id &&
    (target.provider === "codex" || target.provider === "opencode")
  );
}
