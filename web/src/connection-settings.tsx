import { ErrorNotice } from "@jet/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Copy, Laptop, RadioTower, Check } from "lucide-react";
import { useState } from "react";
import { type Target, sshApi, sessionName, routeLabel, write } from "./ssh-api";
import "./session-settings.css";

type Connection = Target & {
  registration?: "enabled" | "disabled" | "detached";
};

export function ConnectionSettings({
  initial,
  close,
  saved,
}: {
  initial: string;
  close: () => void;
  saved: (id: string) => void;
}) {
  const [selected, select] = useState(initial);
  const targets = useQuery({
    queryKey: ["connection-settings", "targets"],
    queryFn: ({ signal }) =>
      sshApi.get<{ items: Target[] }>("targets?include_inactive=true", signal),
  });
  const connections = targets.data?.items ?? [];
  const current = connections.find((connection) => connection.id === selected);
  return (
    <div className="session-settings">
      <ErrorNotice error={targets.error} retry={() => targets.refetch()} />
      <label>
        Session
        <select
          value={selected}
          onChange={(event) => select(event.target.value)}
        >
          <option value="">Choose a saved session</option>
          {connections.map((connection) => (
            <option key={connection.id} value={connection.id}>
              {sessionName(connection)}
            </option>
          ))}
        </select>
      </label>
      {targets.isSuccess && !connections.length && <p>No saved sessions.</p>}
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
      <div className="dialog-actions">
        <button type="button" onClick={close}>
          Close
        </button>
      </div>
    </div>
  );
}

function ConnectionEditor({
  connection,
  saved,
}: {
  connection: Connection;
  saved: () => void;
}) {
  const [label, setLabel] = useState(connection.label);
  const [reviewing, reviewRemoval] = useState(false);
  const registration = connection.registration ?? "enabled";
  const action = useMutation({
    mutationFn: (changes: {
      label?: string;
      registration?: Connection["registration"];
    }) =>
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
      <div className="session-current">
        <span
          className="session-route"
          data-offline={registration !== "enabled" || !connection.active_route}
        >
          {registration === "enabled" ? routeLabel(connection) : registration}
        </span>
        <code title="Session ID">{connection.session_id}</code>
      </div>
      {registration === "enabled" &&
        (connection.transport === "ssh" ? (
          <p>
            Connected directly via SSH. To add a Jet Server, create a pairing
            code in Jet on the session host, then choose Add session → Pair
            here.
          </p>
        ) : (
          <SessionRoutes connection={connection} saved={saved} />
        ))}
      <details open={registration !== "enabled"}>
        <summary>Session options</summary>
        <label>
          Display name
          <input
            value={label}
            maxLength={100}
            onChange={(event) => setLabel(event.target.value)}
          />
        </label>
        <div className="device-actions">
          <button
            type="button"
            disabled={!label.trim() || label.trim() === connection.label}
            onClick={() => action.mutate({ label: label.trim() })}
          >
            Rename
          </button>
          <button
            type="button"
            onClick={() => action.mutate({ registration: "enabled" })}
          >
            Reconnect
          </button>
          {registration === "enabled" && (
            <button
              type="button"
              onClick={() => action.mutate({ registration: "disabled" })}
            >
              Disable
            </button>
          )}
          {registration !== "detached" && (
            <button type="button" onClick={() => reviewRemoval(true)}>
              Detach
            </button>
          )}
        </div>
        {reviewing && (
          <div>
            <p>
              Hide this session and its threads? Reconnect to restore local
              drafts.
              {connection.transport === "local" &&
                " Paired devices will lose access."}
            </p>
            <div className="device-actions">
              <button type="button" onClick={() => reviewRemoval(false)}>
                Cancel
              </button>
              <button
                type="button"
                onClick={() => action.mutate({ registration: "detached" })}
              >
                Detach session
              </button>
            </div>
          </div>
        )}
        {action.error && <p role="alert">{action.error.message}</p>}
      </details>
    </fieldset>
  );
}

type Access = {
  pending: string | null;
  devices: { id: string; name: string }[];
  online: string[];
};
type Ticket = { code: string; device: string; expires_in: number };

function SessionRoutes({
  connection,
  saved,
}: {
  connection: Target;
  saved: () => void;
}) {
  const local = connection.transport === "local";
  const prefix = "targets/" + encodeURIComponent(connection.id);
  const [alias, setAlias] = useState(connection.ssh_host ?? "");
  const [urls, setUrls] = useState((connection.servers ?? []).join("\n"));
  const [copied, setCopied] = useState(false);
  const servers = Array.from(
    new Set(
      urls
        .split(/\s+/)
        .filter(Boolean)
        .map((url) => url.replace(/\/$/, "")),
    ),
  );
  const changed =
    servers.join("\n") !== (connection.servers ?? []).join("\n") ||
    (!local && alias.trim() !== (connection.ssh_host ?? ""));
  const access = useQuery({
    queryKey: ["access", connection.id],
    enabled: local,
    queryFn: ({ signal }) => sshApi.get<Access>(prefix + "/access", signal),
    refetchInterval: 3500,
    gcTime: 0,
  });
  const invite = useMutation({
    mutationFn: () => write<Ticket>(prefix + "/invite", {}),
    gcTime: 0,
    onSuccess: () => {
      setCopied(false);
      void access.refetch();
    },
  });
  const save = useMutation({
    mutationFn: () =>
      sshApi.request<Target>(prefix + "/routes", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          servers,
          ssh_alias: local ? null : alias.trim() || null,
        }),
      }),
    onSuccess: () => {
      saved();
      invite.reset();
      if (local) void access.refetch();
    },
  });
  const revoke = useMutation({
    mutationFn: (id: string) =>
      sshApi.request(prefix + "/devices/" + encodeURIComponent(id), {
        method: "DELETE",
      }),
    onSuccess: () => {
      void access.refetch();
    },
  });
  const pending = access.data?.pending;
  const ticket = invite.data?.device === pending ? invite.data : undefined;
  const error = save.error ?? invite.error ?? revoke.error ?? access.error;
  return (
    <>
      <fieldset
        disabled={save.isPending || invite.isPending || revoke.isPending}
      >
        {!local && (
          <label>
            SSH host or alias (optional)
            <input
              placeholder="user@host"
              value={alias}
              onChange={(event) => setAlias(event.target.value)}
            />
          </label>
        )}
        <label>
          Jet Servers
          <textarea
            rows={2}
            spellCheck={false}
            placeholder="https://relay.example.org"
            value={urls}
            onChange={(event) => setUrls(event.target.value)}
          />
        </label>
        <p>
          One address per line. Jet tries local access, then SSH, then these
          servers in order.
        </p>
        {connection.servers?.map((url) => (
          <div key={url} className="access-row">
            <RadioTower size={15} />
            <span title={url}>{url}</span>
            <strong>
              {local
                ? access.data?.online.includes(url)
                  ? "Online"
                  : "Connecting…"
                : connection.active_route === url
                  ? "Active"
                  : "Standby"}
            </strong>
          </div>
        ))}
        {(changed || save.isPending) && (
          <button className="primary" onClick={() => save.mutate()}>
            Save routes
          </button>
        )}
        {save.isSuccess && !changed && <p role="status">Routes saved.</p>}
        {local && (
          <>
            <h3>Device access</h3>
            {access.data?.devices.map((device) => (
              <div key={device.id} className="access-row">
                <Laptop size={16} />
                <span>{device.name}</span>
                <button onClick={() => revoke.mutate(device.id)}>Revoke</button>
              </div>
            ))}
            {ticket ? (
              <>
                <p>
                  On the other device choose Add session → Pair. This code
                  grants control of this session once and expires in{" "}
                  {Math.round(ticket.expires_in / 60)} minutes.
                </p>
                <div className="access-row">
                  <input
                    type="password"
                    aria-label="One-time pairing code"
                    readOnly
                    value={ticket.code}
                    onFocus={(event) => event.target.select()}
                  />
                  <button
                    onClick={async (event) => {
                      const input = event.currentTarget
                        .previousElementSibling as HTMLInputElement;
                      try {
                        await navigator.clipboard.writeText(ticket.code);
                        setCopied(true);
                      } catch {
                        input.type = "text";
                        input.select();
                      }
                    }}
                  >
                    {copied ? <Check size={14} /> : <Copy size={14} />}
                    {copied ? "Copied" : "Copy code"}
                  </button>
                </div>
              </>
            ) : (
              <>
                <p>
                  {pending
                    ? "A pairing code is already active. A new code will replace it."
                    : "Allow another device to read and control this session."}
                </p>
                <button disabled={changed} onClick={() => invite.mutate()}>
                  {invite.isPending ? "Creating…" : "Create pairing code"}
                </button>
              </>
            )}
            {pending && (
              <button onClick={() => revoke.mutate(pending)}>
                Cancel code
              </button>
            )}
          </>
        )}
        {error && <p role="alert">{error.message}</p>}
      </fieldset>
    </>
  );
}
