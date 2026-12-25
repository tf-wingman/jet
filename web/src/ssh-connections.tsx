import { Laptop, Server, CircleCheck, FolderOpen } from "lucide-react";
import { Dialog, ErrorNotice } from "@jet/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { commandKey } from "./coding-api";
import { useDirectory } from "./sessions";
import {
  type Connector,
  type Operation,
  type RemoteThread,
  type SshModel,
  type Target,
  type TargetForm,
  sessionName,
  routeLabel,
  targetPath,
  sshApi,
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
  const [local, setLocal] = useState(true);
  const [alias, setAlias] = useState("");
  const [label, setLabel] = useState("");
  const connectors = useQuery({
    queryKey: ["connectors"],
    queryFn: ({ signal }) =>
      sshApi.get<{ items: Connector[] }>("connectors", signal),
  });
  const [provider, setProvider] = useState("");
  const tools = connectors.data?.items ?? [];
  const connector = tools.find((item) => item.id === provider) ?? tools[0];
  const [port, setPort] = useState<string>();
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
  function submit(start = false) {
    if (!connector) return;
    const settings: TargetForm = {
      label: label.trim() || (local ? "Local" : alias.trim()),
      alias: local ? "localhost" : alias.trim(),
      ...(local ? { transport: "local" } : {}),
      provider: connector.id,
      port:
        connector.default_port === null
          ? null
          : Number(port || connector.default_port),
      ...(connector.password_required ? { password_file: secret.trim() } : {}),
    };
    connection.mutate(
      {
        path: start ? "targets/start" : verified ? "targets" : "targets/probe",
        settings,
      },
      {
        onSuccess: (target) => {
          if (verified) saved(target);
          else setVerified(target);
        },
      },
    );
  }
  return (
    <Dialog title="Add session" close={close}>
      <form
        className="coding-new-thread"
        onSubmit={(event) => {
          event.preventDefault();
          if (!busy) submit();
        }}
      >
        <ErrorNotice
          error={connectors.error}
          retry={() => connectors.refetch()}
        />
        <fieldset disabled={busy || !connector}>
          <div className="host-mode">
            <button
              type="button"
              aria-pressed={!local}
              onClick={() => {
                setLocal(false);
                invalidate();
              }}
            >
              <Server size={17} /> SSH
            </button>
            <button
              type="button"
              aria-pressed={local}
              onClick={() => {
                setLocal(true);
                invalidate();
              }}
            >
              <Laptop size={17} /> Local
            </button>
          </div>
          <p>
            {local
              ? "Use the coding tool on the machine running Jet."
              : "Use a host from your OpenSSH configuration or enter user@host."}
          </p>
          {!local && (
            <label>
              SSH host or alias
              <input
                required
                placeholder="user@host"
                value={alias}
                onChange={(event) => {
                  setAlias(event.target.value);
                  invalidate();
                }}
              />
            </label>
          )}
          <label>
            Connection name
            <input
              placeholder={local ? "Local" : alias || "Optional display name"}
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
              value={connector?.id ?? ""}
              onChange={(event) => {
                setProvider(event.target.value);
                setPort(undefined);
                setSecret("");
                invalidate();
              }}
            >
              {tools.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
          {connector && connector.default_port !== null && (
            <label>
              {connector.name} port on host
              <input
                type="number"
                min={1}
                max={65535}
                required
                value={port ?? connector.default_port}
                onChange={(event) => {
                  setPort(event.target.value);
                  invalidate();
                }}
              />
            </label>
          )}
          {connector?.password_required && (
            <label>
              {connector.name} password file on this computer
              <input
                required
                value={secret}
                onChange={(event) => {
                  setSecret(event.target.value);
                  invalidate();
                }}
              />
            </label>
          )}
        </fieldset>
        {verified && (
          <p className="host-verified" role="status">
            <CircleCheck size={17} /> {verified.account}@{verified.hostname} ·{" "}
            {tool(verified)} {verified.version}
          </p>
        )}
        {connection.error && <p role="alert">{connection.error.message}</p>}
        <div className="dialog-actions">
          <button type="button" onClick={close}>
            Close
          </button>
          {connection.error && !verified && (
            <button type="button" disabled={busy} onClick={() => submit(true)}>
              Start runtime on this host
            </button>
          )}
          <button
            type="submit"
            className="primary"
            disabled={busy || !connector}
          >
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

type Create = {
  key: string;
  workspace: string;
  title: string;
  model?: string;
  effort?: string;
};

function RecentProjects({ target }: { target: Target }) {
  const { threads } = useDirectory(target, false);
  const paths = [...new Set(threads.map((thread) => thread.workspace))];
  return <datalist id="recent-projects">
    {paths.map((path) => <option key={path} value={path} />)}
  </datalist>;
}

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
  const destination = targets.find((item) => item.id === target);
  const [title, setTitle] = useState("");
  const [workspace, setWorkspace] = useState("");
  const [model, setModel] = useState("");
  const [effort, setEffort] = useState("");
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
            model: model || undefined,
            effort: effort || undefined,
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
                setModel("");
                setEffort("");
              }}
            >
              <option value="">Select a session</option>
              {targets.map((item) => (
                <option key={item.id} value={item.id}>
                  {sessionName(item)} · {routeLabel(item)}
                </option>
              ))}
            </select>
          </label>
          <label>
            Thread name
            <input
              placeholder="What are you working on?"
              required
              maxLength={200}
              value={title}
              onChange={(event) => setTitle(event.target.value)}
            />
          </label>
          <label>
            <span className="host-directory-label">
              <FolderOpen size={15} /> Project directory
            </span>
            <input
              required
              placeholder="/path/to/project"
              list="recent-projects"
              autoComplete="off"
              value={workspace}
              onChange={(event) => setWorkspace(event.target.value)}
            />
          </label>
          {destination && <RecentProjects target={destination} />}
        </fieldset>
        {target && !request && (
          <SshModelFields
            target={target}
            model={model}
            effort={effort}
            setModel={setModel}
            setEffort={setEffort}
          />
        )}
        {create.error && <p role="alert">{create.error.message}</p>}
        {create.data?.message && <p role="status">{create.data.message}</p>}
        <div className="dialog-actions">
          <button type="button" onClick={add}>
            Add session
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

export function SshModelFields({
  target,
  model,
  effort,
  setModel,
  setEffort,
}: {
  target: string;
  model: string;
  effort: string;
  setModel: (model: string) => void;
  setEffort: (effort: string) => void;
}) {
  const choices = useQuery({
    queryKey: ["ssh", "models", target],
    queryFn: ({ signal }) =>
      sshApi.get<{ items: SshModel[] }>(
        `targets/${encodeURIComponent(target)}/models`,
        signal,
      ),
  });
  const models = choices.data?.items ?? [];
  const efforts = models.find((item) => item.id === model)?.efforts ?? [];
  return (
    <fieldset>
      <label>
        Model
        <select
          value={model}
          onChange={(event) => {
            setModel(event.target.value);
            setEffort("");
          }}
        >
          <option value="">Provider default</option>
          {model && !models.some((item) => item.id === model) && (
            <option value={model}>{model}</option>
          )}
          {models.map((item) => (
            <option key={item.id} value={item.id}>
              {item.label}
            </option>
          ))}
        </select>
      </label>
      {efforts.length > 0 && (
        <label>
          Reasoning
          <select
            value={effort}
            onChange={(event) => setEffort(event.target.value)}
          >
            <option value="">Model default</option>
            {efforts.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        </label>
      )}
    </fieldset>
  );
}
