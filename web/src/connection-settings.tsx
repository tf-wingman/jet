import { ErrorNotice } from "@jet/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { type Target, sshApi, sessionName, tool } from "./ssh-api";

type Connection = Target & {
  registration?: "enabled" | "disabled" | "detached";
};

export function ConnectionSettings({ initial, close, saved }: { initial: string; close: () => void; saved: (id: string) => void }) {
  const [selected, select] = useState(initial);
  const targets = useQuery({
    queryKey: ["connection-settings", "targets"],
    queryFn: ({ signal }) =>
      sshApi.get<{ items: Target[] }>("targets?include_inactive=true", signal),
  });
  const connections = targets.data?.items ?? [];
  const current = connections.find((connection) => connection.id === selected);
  return (
    <>
      <ErrorNotice error={targets.error} retry={() => targets.refetch()}/>
      <label>
        Session
        <select value={selected} onChange={(event) => select(event.target.value)}>
          <option value="">Choose a saved session</option>
          {connections.map((connection) => (
            <option key={connection.id} value={connection.id}>{sessionName(connection)}</option>
          ))}
        </select>
      </label>
      {current && (
        <ConnectionEditor
          key={current.id}
          connection={current}
          saved={() => {
            saved(current.id);
            void targets.refetch();
          }}
        />
      )}
      <div className="dialog-actions"><button type="button" onClick={close}>Close</button></div>
    </>
  );
}

function ConnectionEditor({ connection, saved }: { connection: Connection; saved: () => void }) {
  const [label, setLabel] = useState(connection.label);
  const [reviewing, reviewRemoval] = useState(false);
  const registration = connection.registration ?? "enabled";
  const action = useMutation({
    mutationFn: (changes: { label?: string; registration?: Connection["registration"] }) =>
      sshApi.request(`targets/${encodeURIComponent(connection.id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(changes),
      }),
    onSuccess: () => {
      reviewRemoval(false);
      saved();
    },
  });
  return (
    <fieldset disabled={action.isPending}>
      <p>
        {tool(connection)} {connection.version} · {connection.account}@{connection.hostname}
        {" · "}{registration}
      </p>
      <label>
        Connection name
        <input value={label} maxLength={100} onChange={(event) => setLabel(event.target.value)} />
      </label>
      <button
        type="button"
        disabled={!label.trim() || label.trim() === connection.label}
        onClick={() => action.mutate({ label: label.trim() })}
      >
        Rename connection
      </button>
      <button type="button" onClick={() => action.mutate({ registration: "enabled" })}>
        Reconnect
      </button>
      {registration === "enabled" && (
        <button type="button" onClick={() => action.mutate({ registration: "disabled" })}>
          Disable
        </button>
      )}
      {registration !== "detached" && (
        <button type="button" onClick={() => reviewRemoval(true)}>Detach connection</button>
      )}
      {reviewing && (
        <div>
          <p>Hide this source and its threads from the Inbox. Reconnect to recover its drafts and pending operations.</p>
          <button type="button" onClick={() => reviewRemoval(false)}>Cancel</button>
          <button type="button" onClick={() => action.mutate({ registration: "detached" })}>Detach</button>
        </div>
      )}
      <ErrorNotice error={action.error} retry={() => {
        if (action.variables) action.mutate(action.variables);
      }} />
    </fieldset>
  );
}
