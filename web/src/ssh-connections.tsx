import { Dialog } from "@air-command/ui";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { commandKey } from "./coding-api";
import {
  type Operation,
  type RemoteThread,
  type Target,
  type TargetForm,
  targetPath,
  tool,
  write,
} from "./ssh-api";

export function AddHost({
  close,
  saved,
}: {
  close: () => void;
  saved: (target: Target) => void;
}) {
  const [alias, setAlias] = useState("");
  const [label, setLabel] = useState("");
  const [provider, setProvider] = useState<Target["provider"]>("codex");
  const [port, setPort] = useState(49374);
  const [secret, setSecret] = useState("");
  const [verified, setVerified] = useState<Target>();
  const connection = useMutation({
    mutationFn: ({ path, settings }: { path: string; settings: TargetForm }) =>
      write<Target>(path, settings),
  });
  const busy = connection.isPending;
  function invalidate() {
    if (verified) setVerified(undefined);
    connection.reset();
  }
  function submit() {
    const settings: TargetForm = {
      label: label.trim() || alias.trim(),
      alias: alias.trim(),
      provider,
      port,
      ...(provider === "opencode" ? { password_file: secret.trim() } : {}),
    };
    connection.mutate(
      { path: verified ? "targets" : "targets/probe", settings },
      {
        onSuccess: (target) => {
          if (verified) saved(target);
          else setVerified(target);
        },
      },
    );
  }
  return (
    <Dialog title="Add SSH connection" close={close}>
      <form
        className="coding-new-thread"
        onSubmit={(event) => {
          event.preventDefault();
          if (!busy) submit();
        }}
      >
        <fieldset disabled={busy}>
          <label>
            SSH host or alias
            <input
              required
              value={alias}
              onChange={(event) => {
                setAlias(event.target.value);
                invalidate();
              }}
            />
          </label>
          <label>
            Connection name
            <input
              maxLength={100}
              value={label}
              onChange={(event) => {
                setLabel(event.target.value);
                invalidate();
              }}
            />
          </label>
          <label>
            Coding tool
            <select
              value={provider}
              onChange={(event) => {
                setProvider(event.target.value as Target["provider"]);
                invalidate();
              }}
            >
              <option value="codex">Codex</option>
              <option value="opencode">OpenCode</option>
            </select>
          </label>
          {provider === "opencode" && (
            <>
              <label>
                OpenCode port on host
                <input
                  type="number"
                  min={1}
                  max={65535}
                  value={port}
                  onChange={(event) => {
                    setPort(event.target.valueAsNumber);
                    invalidate();
                  }}
                />
              </label>
              <label>
                OpenCode password file on this computer
                <input
                  required
                  value={secret}
                  onChange={(event) => {
                    setSecret(event.target.value);
                    invalidate();
                  }}
                />
              </label>
            </>
          )}
        </fieldset>
        {verified && (
          <p role="status">
            {verified.account}@{verified.hostname} · {tool(verified)}{" "}
            {verified.version}
          </p>
        )}
        {connection.error && <p role="alert">{connection.error.message}</p>}
        <div className="dialog-actions">
          <button type="button" onClick={close}>
            Close
          </button>
          <button type="submit" className="primary" disabled={busy}>
            {busy
              ? "Connecting…"
              : verified
                ? "Save connection"
                : "Test connection"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

type Create = { key: string; workspace: string; title: string };

export function CreateRemoteThread({
  targets,
  selected,
  add,
  close,
  opened,
}: {
  targets: Target[];
  selected: string | undefined;
  add: () => void;
  close: () => void;
  opened: (thread: RemoteThread) => void;
}) {
  const [target, setTarget] = useState(selected ?? targets[0]?.id ?? "");
  const [title, setTitle] = useState("");
  const [workspace, setWorkspace] = useState("");
  const [request, setRequest] = useState<Create>();
  const create = useMutation({
    mutationFn: (request: Create) =>
      write<Operation>(targetPath(target), request),
    onSuccess: (result) => {
      if (result.thread) opened(result.thread);
      if (result.state === "rejected") setRequest(undefined);
    },
  });
  return (
    <Dialog title="New thread" close={close}>
      <form
        className="coding-new-thread"
        onSubmit={(event) => {
          event.preventDefault();
          if (create.isPending || !target) return;
          const body = request ?? {
            key: commandKey(),
            workspace: workspace.trim(),
            title: title.trim(),
          };
          setRequest(body);
          create.mutate(body);
        }}
      >
        <fieldset disabled={create.isPending || !!request}>
          <label>
            Destination
            <select
              required
              value={target}
              onChange={(event) => {
                setTarget(event.target.value);
                setWorkspace("");
              }}
            >
              <option value="">Select a connection</option>
              {targets.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label} · {tool(item)}
                </option>
              ))}
            </select>
          </label>
          <label>
            Thread name
            <input
              required
              maxLength={200}
              value={title}
              onChange={(event) => setTitle(event.target.value)}
            />
          </label>
          <label>
            Remote directory
            <input
              required
              placeholder="/path/to/project"
              value={workspace}
              onChange={(event) => setWorkspace(event.target.value)}
            />
          </label>
        </fieldset>
        {create.error && <p role="alert">{create.error.message}</p>}
        {create.data?.message && <p role="status">{create.data.message}</p>}
        <div className="dialog-actions">
          <button type="button" onClick={add}>
            Add connection
          </button>
          <button type="button" onClick={close}>
            Close
          </button>
          <button
            className="primary"
            type="submit"
            disabled={!target || create.isPending}
          >
            {create.isPending
              ? "Creating…"
              : request
                ? "Check creation"
                : "Create thread"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
