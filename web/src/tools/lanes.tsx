import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ErrorNotice } from "@jet/ui";
import { sshApi, type Target } from "../ssh-api";
import type { Assignment } from "./types";

const shared = Array.from(
  { length: 9 },
  (_, index) => "chrome_0" + (index + 1),
);
const lanes = [...shared, "chrome_isolated", "chrome_vault"];

type Health = {
  helper: boolean;
  npx: boolean;
  chromium: boolean;
  claims: Record<
    string,
    { sessions: number; tabs: number; exclusive: boolean } | null
  >;
};

function describe(name: string, health?: Health) {
  const id = name.slice(7);
  if (health && !health.npx) return "Missing npx";
  if (id === "isolated")
    return health && !health.chromium
      ? "Missing Chromium"
      : "Temporary profile";
  if (health && !health.helper) return "Missing chrome-lane";
  const stats = health?.claims[name];
  if (stats === null) return "Check failed";
  if (stats?.exclusive) return "Exclusive access in use";
  if (stats)
    return stats.sessions + " registered · " + stats.tabs + " tabs claimed";
  return id === "vault"
    ? "Signed-in profile · 9221"
    : "Port " + (9221 + Number(id));
}

function change(
  items: Assignment[],
  session: string,
  changes: Map<string, boolean>,
) {
  const next = [...items];
  for (const [name, enable] of changes) {
    const i = next.findIndex((item) => item.tool.name === name);
    if (i === -1) {
      if (enable)
        next.push({
          tool: { kind: "lane", name },
          enabled: true,
          sessions: [session],
        });
      continue;
    }
    const item = next[i];
    const sessions = new Set(item.sessions);
    if (enable) sessions.add(session);
    else sessions.delete(session);
    next[i] = { ...item, sessions: [...sessions] };
  }
  return next;
}

type Props = {
  target: Target;
  items: Assignment[];
  save: (items: Assignment[]) => void;
  busy: boolean;
};

export function BrowserLanes({ target, items, save, busy }: Props) {
  const [changes, setChanges] = useState(new Map<string, boolean>());
  const session = target.session_id;
  const health = useQuery({
    queryKey: ["tools", "lanes", target.id, session],
    enabled: false,
    gcTime: 0,
    queryFn: ({ signal }) =>
      sshApi.get<Health>(
        "tools/" + encodeURIComponent(target.id) + "/lanes",
        signal,
      ),
  });
  return (
    <>
      <p className="muted">
        Assign shared Chrome lanes to this session. Jet claims new tabs for each
        agent. Choose Vault only for work that needs your signed-in profile.
      </p>
      <ErrorNotice error={health.error} retry={() => health.refetch()} />
      <div className="lane-list">
        {lanes.map((name) => {
          const owner = items.find(
            ({ tool }) =>
              tool.name === name ||
              (tool.kind === "plugin" &&
                tool.contributes.some((row) => row.name === name)),
          );
          const locked =
            owner && (owner.tool.kind !== "lane" || !owner.enabled);
          const assigned = !!owner?.sessions.includes(session);
          const label =
            name === "chrome_vault"
              ? "Vault"
              : name === "chrome_isolated"
                ? "Isolated"
                : "Chrome " + name.slice(7);
          return (
            <label key={name}>
              <input
                type="checkbox"
                aria-label={label}
                disabled={busy || locked}
                checked={changes.get(name) ?? assigned}
                onChange={(event) => {
                  const next = new Map(changes);
                  if (event.target.checked === assigned) next.delete(name);
                  else next.set(name, event.target.checked);
                  setChanges(next);
                }}
              />
              <span>
                {label}
                <small>
                  {locked
                    ? "See " + owner.tool.name + " in Library"
                    : describe(name, health.data)}
                </small>
              </span>
            </label>
          );
        })}
      </div>
      <div className="dialog-actions">
        <button
          disabled={health.isFetching}
          onClick={() => void health.refetch()}
        >
          {health.isFetching ? "Checking…" : "Check lanes"}
        </button>
        <button
          className="primary"
          disabled={!changes.size || busy}
          onClick={() => save(change(items, session, changes))}
        >
          Save lanes
        </button>
      </div>
    </>
  );
}
