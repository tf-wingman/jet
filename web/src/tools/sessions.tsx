import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { ErrorNotice } from "@jet/ui";
import { sessionName, sshApi, write, type Target } from "../ssh-api";
import { eligible, type Assignment, type Library } from "./types";
import { BrowserLanes } from "./lanes";
import { Credentials } from "./credentials";
import { Inventory } from "./inventory";

type Status = {
  current: boolean;
  assigned: string[];
  missing: string[];
  credentials: string[];
  launcher: string | null;
};

type Props = {
  library: Library;
  save: (items: Assignment[]) => void;
  edit: (item: Assignment) => void;
  busy: boolean;
};

function Profile({
  target,
  library,
  busy,
  save,
  edit,
}: Props & { target: Target }) {
  const base = "tools/" + encodeURIComponent(target.id);
  const cache = useQueryClient();
  const key = ["tools", "status", target.id];
  const status = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => sshApi.get<Status>(base + "/status", signal),
  });
  const sync = useMutation({
    mutationFn: () => write<Status>(base + "/sync", {}),
    onSuccess: (value) => {
      cache.setQueryData(key, value);
      void cache.invalidateQueries({ queryKey: ["tools", "pending"] });
    },
  });
  const data = status.data;
  return (
    <>
      <ErrorNotice error={status.error} retry={() => status.refetch()} />
      {status.isPending && <p role="status">Checking profile…</p>}
      {data && (
        <>
          <div className="tool-row">
            <span>
              <strong role="status">
                {data.current
                  ? data.launcher
                    ? "Profile synced"
                    : "No profile yet"
                  : "Changes to sync"}
              </strong>
              <small>
                {data.assigned.length
                  ? data.assigned.join(", ")
                  : "No tools assigned"}
              </small>
            </span>
            <button
              disabled={sync.isPending || status.isFetching}
              onClick={() => sync.mutate()}
            >
              <RefreshCw size={14} />
              {sync.isPending ? "Syncing…" : "Sync profile"}
            </button>
          </div>
          {sync.error && <p role="alert">{sync.error.message}</p>}
          {!!data.missing.length && (
            <p role="alert">Missing credentials · {data.missing.join(", ")}</p>
          )}
          <p className="muted">
            {target.provider === "codex"
              ? "Start a new Codex thread to load changes. Running threads keep their current tools."
              : "Jet connects MCP servers for each new turn. OpenCode plugin changes require the Jet launcher."}
          </p>
          {data.launcher && (
            <label>
              Optional CLI launcher
              <input
                readOnly
                value={data.launcher}
                onFocus={(e) => e.currentTarget.select()}
              />
              <small>
                Run on the selected host to use this profile. Your usual CLI
                settings stay intact.
              </small>
            </label>
          )}
          <Credentials
            base={base}
            names={data.credentials}
            refresh={() => void status.refetch()}
          />
        </>
      )}
      <details className="tool-lanes">
        <summary>Browser lanes</summary>
        <BrowserLanes
          key={library.revision}
          items={library.items}
          target={target}
          save={save}
          busy={busy}
        />
      </details>
      <Inventory
        base={base}
        target={target}
        edit={edit}
        items={library.items}
      />
    </>
  );
}

export function ToolSessions(props: Props) {
  const [selected, select] = useState("");
  const targets = useQuery({
    queryKey: ["ssh", "targets"],
    queryFn: ({ signal }) => sshApi.get<{ items: Target[] }>("targets", signal),
  });
  const sessions = targets.data?.items.filter(eligible) ?? [];
  const target = sessions.find((item) => item.id === selected) ?? sessions[0];
  return (
    <section className="tool-profiles" aria-label="Session tools">
      <ErrorNotice error={targets.error} retry={() => targets.refetch()} />
      {targets.data && !target && (
        <p className="muted">
          Add a local or SSH session to sync tools. Paired sessions are managed
          on their host.
        </p>
      )}
      {target && (
        <>
          <label>
            Session
            <select
              value={target.id}
              onChange={(event) => select(event.target.value)}
            >
              {sessions.map((item) => (
                <option value={item.id} key={item.id}>
                  {sessionName(item)}
                </option>
              ))}
            </select>
          </label>
          <Profile key={target.id} target={target} {...props} />
        </>
      )}
    </section>
  );
}
