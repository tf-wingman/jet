import { Api } from "@jet/ui";
import type { WorkSummary } from "./models";

export type Connector = {
  id: string;
  name: string;
  default_port: number | null;
  password_required: boolean;
  native_archive: boolean;
};

export type Target = {
  id: string;
  label: string;
  alias: string;
  session_id: string;
  direct?: boolean;
  transport: "local" | "ssh" | "paired";
  ssh_host?: string | null;
  servers: string[];
  routes: string[];
  active_route: string | null;
  provider: string;
  connector: Connector;
  port: number | null;
  account: string;
  hostname: string;
  version: string;
};

export type TargetForm = Pick<
  Target,
  "label" | "alias" | "provider" | "port"
> & {
  transport?: "local" | "ssh";
  password_file?: string;
};

export type RemoteThread = {
  target: string;
  id: string;
  title: string;
  workspace: string;
  updated: number | null;
  activity: string | null;
  waiting_for_decision?: boolean;
  archived: boolean;
  model?: string;
  effort?: string;
  revision?: number;
};

export type SshModel = { id: string; label: string; efforts: string[] };
export type ThreadPage = { items: RemoteThread[]; next_cursor: string | null };
export type Message = {
  id: string;
  role: "user" | "assistant";
  text: string;
  work?: WorkSummary;
};
export type ContextUsage = { used: number; limit: number | null };
export type History = {
  context?: ContextUsage | null;
  thread: RemoteThread;
  items: Message[];
  next_cursor: string | null;
};
export type Operation = {
  state: string;
  message?: string;
  thread?: RemoteThread;
  turn_id?: string;
};
export type Activity = {
  context?: ContextUsage | null;
  started_at_ms?: number;
  observed_revision?: string;
  input_revision?: string;
  queued_message?: string;
  waiting_for_input?: boolean;
  state: string;
  turn_id?: string;
  reply: string;
  actions?: string[];
  decisions: {
    id: string;
    prompt: {
      title: string;
      detail: string;
      choices: { id: string; label: string }[];
      allow_text?: boolean;
    };
  }[];
};

export const sshApi = new Api("/api/v1");

export function write<T>(path: string, data: unknown) {
  return sshApi
    .request<T>(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    })
    .then((response) => response.data);
}

export function targetPath(target: string) {
  return `targets/${encodeURIComponent(target)}/threads`;
}

export function threadPath(target: string, id: string) {
  return `${targetPath(target)}/${encodeURIComponent(id)}`;
}

export function threadUrl(target: string, id: string) {
  return `/threads/${encodeURIComponent(target)}/${encodeURIComponent(id)}`;
}

export function pageQuery(cursor: string | null, archived?: boolean) {
  const params = new URLSearchParams();
  if (cursor) params.set("cursor", cursor);
  if (archived) params.set("archived", "true");
  const query = params.toString();
  return query ? `?${query}` : "";
}

export function tool(target: Target) {
  return target.connector.name;
}

export function address(target: Target) {
  return target.account + "@" + target.hostname;
}

export function sessionName(target: Target) {
  return address(target) + ":" + tool(target);
}

export function routeLabel(target: Target) {
  const route =
    target.active_route === undefined ? target.transport : target.active_route;
  if (route === "local") return "Local";
  if (route === "ssh") return "SSH";
  if (route?.startsWith("http")) return "Jet Server";
  return "Offline";
}
