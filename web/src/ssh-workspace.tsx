import { ZoomControls } from "./zoom";
import { Api, ApiError, Dialog, ErrorNotice, ThemePicker } from "@air-command/ui";
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import { Link, useNavigate, useParams } from "react-router-dom";
import remarkGfm from "remark-gfm";
import { commandKey, useAttachmentUpload, useStoredSubmission } from "./coding-api";
import { AttachmentList, AttachmentPicker } from "./attachment-fields";
import { ConnectionSettings } from "./connection-settings";
import { previousThread, rememberThread } from "./inbox-selection";
import { WorkEvidencePanel } from "./work-evidence";
import { readingPosition, restorePosition, savedReadingPosition } from "./reading-position";
import type { Attachment } from "./models";
import {
  type Activity,
  type History,
  type Operation,
  type RemoteThread,
  type Target,
  type ThreadPage,
  pageQuery,
  sshApi,
  targetPath,
  threadPath,
  threadUrl,
  tool,
  write,
} from "./ssh-api";
import { AddHost, CreateRemoteThread, SshModelFields } from "./ssh-connections";
import {
  AddCluster,
  ClusterConversation,
  ClusterThreads,
  NewClusterThread,
  clusterKey,
  clusterUrl,
  type Cluster,
} from "./wingman-integration";
import {
  downloadLegacyBrowserState,
  hasLegacyState,
  importLegacyBrowser,
  matchingCluster,
  readLegacyBrowserState,
} from "./legacy-import";
import "./transcript.css";
import "./ssh-workspace.css";

const targetsKey = ["ssh", "targets"];

export function SshWorkspace({ restoreSelection = false }: { restoreSelection?: boolean }) {
  const { targetId, nativeId, clusterId, clusterThread } = useParams();
  const navigate = useNavigate();
  const cache = useQueryClient();
  const [dialog, showDialog] = useState<
    | "connection"
    | "add-cluster"
    | "new"
    | "create-ssh"
    | "create-cluster"
    | "preferences"
  >();
  const [destination, setDestination] = useState("");
  const [importStatus, setImportStatus] = useState("");
  const [filter, setFilter] = useState("");
  const [selected, setSelected] = useState("");
  const [archived, setArchived] = useState(false);
  const targets = useQuery({
    queryKey: targetsKey,
    queryFn: ({ signal }) => sshApi.get<{ items: Target[] }>("targets", signal),
  });
  const items = targets.data?.items ?? [];
  const current = items.find((item) => item.id === targetId);
  const clusters = useQuery({
    queryKey: clusterKey,
    queryFn: ({ signal }) =>
      sshApi.get<{ items: Cluster[] }>("clusters", signal),
  });
  const clusterItems = clusters.data?.items ?? [];
  const currentCluster = clusterItems.find(
    (cluster) => cluster.id === clusterId,
  );
  const legacyCluster = matchingCluster(clusterItems);
  const destinationCluster = clusterItems.find(
    (cluster) => cluster.id === destination,
  );
  useEffect(() => {
    if (!restoreSelection || !targets.isFetched || !clusters.isFetched) return;
    const previous = previousThread();
    if (!previous) return;
    if (previous.kind === "ssh" && targets.data?.items.some((item) => item.id === previous.target))
      void navigate(threadUrl(previous.target, previous.thread), { replace: true });
    if (previous.kind === "cluster" && clusters.data?.items.some((cluster) => cluster.id === previous.target))
      void navigate(clusterUrl(previous.target, previous.thread), { replace: true });
  }, [restoreSelection, targets.isFetched, targets.data, clusters.isFetched, clusters.data, navigate]);
  function newThread() {
    setDestination(currentCluster?.id ?? current?.id ?? selected);
    showDialog(clusterItems.length ? "new" : "create-ssh");
  }
  function finishImport(result: ReturnType<typeof importLegacyBrowser>, cluster: Cluster) {
    setImportStatus(
      `Copied ${result.imported} settings and drafts.` +
        (result.unmatched ? ` ${result.unmatched} records had an unverified endpoint.` : ""),
    );
    if (result.previousThread && !result.unmatched) {
      showDialog(undefined);
      void navigate(clusterUrl(cluster.id, result.previousThread));
    }
  }
  return (
    <div className="coding-app">
      <main className="coding-workspace ssh-workspace">
        <aside className="coding-fleet" aria-label="Threads">
          <header className="coding-fleet-heading">
            <strong>Air Command</strong>
          </header>
          <div className="coding-inbox-content">
            <nav className="coding-inbox-actions" aria-label="Connections">
              <button type="button" onClick={newThread}>
                New thread
              </button>
              <button type="button" onClick={() => showDialog("connection")}>
                Add SSH connection
              </button>
              {clusters.data && (
                <button type="button" onClick={() => showDialog("add-cluster")}>
                  Add Wingman cluster
                </button>
              )}
              <button type="button" onClick={() => showDialog("preferences")}>
                Preferences
              </button>
            </nav>
            <label>
              Connection
              <select
                value={selected}
                onChange={(event) => setSelected(event.target.value)}
              >
                <option value="">All connections</option>
                {items.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label} · {tool(item)}
                  </option>
                ))}
                {clusterItems.map((cluster) => (
                  <option key={cluster.id} value={cluster.id}>
                    {cluster.label} · Wingman
                  </option>
                ))}
              </select>
            </label>
            <label>
              Find thread
              <input
                type="search"
                value={filter}
                onChange={(event) => setFilter(event.target.value)}
              />
            </label>
            <label>
              <input
                type="checkbox"
                checked={archived}
                onChange={(event) => setArchived(event.target.checked)}
              />{" "}
              Archived threads
            </label>
            {items
              .filter((item) => !selected || selected === item.id)
              .map((item) => (
                <RemoteDirectory
                  key={item.id}
                  target={item}
                  filter={filter}
                  archived={archived}
                />
              ))}
            {clusterItems
              .filter((cluster) => !selected || selected === cluster.id)
              .map((cluster) => (
                <ClusterThreads
                  key={cluster.id}
                  cluster={cluster}
                  filter={filter}
                  archived={archived}
                />
              ))}
            <ErrorNotice
              error={targets.error}
              retry={() => targets.refetch()}
            />
          </div>
        </aside>
        <section className="coding-detail" aria-label="Conversation">
          {currentCluster && clusterThread ? (
            <ClusterConversation
              key={clusterUrl(currentCluster.id, clusterThread)}
              cluster={currentCluster}
              id={clusterThread}
            />
          ) : current && nativeId ? (
            <Conversation
              key={threadPath(current.id, nativeId)}
              target={current}
              id={nativeId}
            />
          ) : (
            <p className="coding-note">
              {targets.error instanceof ApiError && targets.error.status === 401
                ? "Open the sign-in link from air-command-service login-url."
                : (targetId && targets.data) || (clusterId && clusters.data)
                  ? "The selected connection is unavailable."
                  : items.length || clusterItems.length
                    ? "Select a thread"
                    : "Add a connection to get started."}
            </p>
          )}
        </section>
        {dialog === "connection" && (
          <AddHost
            close={() => showDialog(undefined)}
            saved={() => {
              void cache.invalidateQueries({ queryKey: targetsKey });
              showDialog(undefined);
            }}
          />
        )}
        {dialog === "new" && (
          <Dialog title="New thread" close={() => showDialog(undefined)}>
            <label>
              Destination
              <select
                value={destination}
                onChange={(event) => setDestination(event.target.value)}
              >
                <option value="">Select a connection</option>
                {items.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label} · {tool(item)}
                  </option>
                ))}
                {clusterItems.map((cluster) => (
                  <option key={cluster.id} value={cluster.id}>
                    {cluster.label} · Wingman
                  </option>
                ))}
              </select>
            </label>
            <div className="dialog-actions">
              <button type="button" onClick={() => showDialog(undefined)}>
                Close
              </button>
              <button type="button" onClick={() => showDialog("connection")}>
                Add SSH connection
              </button>
              <button type="button" onClick={() => showDialog("add-cluster")}>
                Add Wingman cluster
              </button>
              <button
                type="button"
                className="primary"
                disabled={!destination}
                onClick={() =>
                  showDialog(
                    destinationCluster ? "create-cluster" : "create-ssh",
                  )
                }
              >
                Continue
              </button>
            </div>
          </Dialog>
        )}
        {dialog === "add-cluster" && (
          <AddCluster
            close={() => showDialog(undefined)}
            saved={() => {
              void cache.invalidateQueries({ queryKey: clusterKey });
              showDialog(undefined);
            }}
          />
        )}
        {dialog === "create-cluster" && destinationCluster && (
          <NewClusterThread
            cluster={destinationCluster}
            close={() => showDialog(undefined)}
            opened={(id) => {
              void cache.invalidateQueries({
                queryKey: ["cluster-inbox", destinationCluster.id],
              });
              showDialog(undefined);
              void navigate(clusterUrl(destinationCluster.id, id));
            }}
          />
        )}
        {dialog === "create-ssh" && (
          <CreateRemoteThread
            targets={items}
            selected={
              items.some((item) => item.id === destination)
                ? destination
                : undefined
            }
            add={() => showDialog("connection")}
            close={() => showDialog(undefined)}
            opened={(thread) => {
              void cache.invalidateQueries({
                queryKey: ["ssh", "directory", thread.target],
              });
              showDialog(undefined);
              void navigate(threadUrl(thread.target, thread.id));
            }}
          />
        )}
        {dialog === "preferences" && (
          <Dialog title="Preferences" close={() => showDialog(undefined)}>
            <ThemePicker />
            <ZoomControls />
            <ConnectionSettings saved={(id) => {
              if (id === selected) setSelected("");
              void cache.invalidateQueries({ queryKey: targetsKey });
              void cache.invalidateQueries({ queryKey: clusterKey });
              void cache.invalidateQueries({ queryKey: ["ssh", "directory", id] });
              void cache.invalidateQueries({ queryKey: ["cluster-inbox", id] });
            }} />
            {clusters.data && <Link to="/cluster">Connect directly to an existing cluster</Link>}
            {legacyCluster && hasLegacyState() && (
              <button
                type="button"
                onClick={() => {
                  finishImport(importLegacyBrowser(legacyCluster), legacyCluster);
                }}
              >
                Import Wingman browser drafts and preferences
              </button>
            )}
            {hasLegacyState() && (
              <button type="button" onClick={downloadLegacyBrowserState}>
                Export Wingman browser drafts and preferences
              </button>
            )}
            {!!clusterItems.length && (
              <label>
                Import Wingman browser export
                <input
                  type="file"
                  accept="application/json,.json"
                  onChange={(event) => {
                    const input = event.currentTarget;
                    const file = input.files?.[0];
                    input.value = "";
                    if (!file) return;
                    void readLegacyBrowserState(file).then((state) => {
                      const cluster = matchingCluster(clusterItems, state);
                      if (!cluster) throw new Error("Add and verify the cluster from the browser export first.");
                      finishImport(importLegacyBrowser(cluster, state), cluster);
                    }).catch((error: unknown) => {
                      setImportStatus(error instanceof Error ? error.message : "The browser export could not be read.");
                    });
                  }}
                />
              </label>
            )}
            {importStatus && <p role="status">{importStatus}</p>}
          </Dialog>
        )}
      </main>
    </div>
  );
}

function RemoteDirectory({
  target,
  filter,
  archived,
}: {
  target: Target;
  filter: string;
  archived: boolean;
}) {
  const query = useInfiniteQuery({
    queryKey: ["ssh", "directory", target.id, archived],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      sshApi.get<ThreadPage>(
        targetPath(target.id) + pageQuery(pageParam, archived),
        signal,
      ),
    getNextPageParam: (page) => page.next_cursor,
  });
  const threads = query.data?.pages.flatMap((page) => page.items) ?? [];
  const matches = threads.filter((thread) =>
    `${target.label} ${tool(target)} ${thread.title} ${thread.workspace}`
      .toLowerCase()
      .includes(filter.toLowerCase().trim()),
  );
  return (
    <section className="coding-inbox-group" aria-label={target.label}>
      <h2>
        {target.label} · {tool(target)}
      </h2>
      <ul className="coding-inbox-threads">
        {matches.map((thread) => (
          <li key={thread.id}>
            <Link to={threadUrl(target.id, thread.id)}>
              <strong>{thread.title}</strong>
              <span>{thread.workspace}</span>
            </Link>
          </li>
        ))}
      </ul>
      {query.isPending && <p className="coding-note">Loading threads…</p>}
      {query.data && !matches.length && !query.hasNextPage && (
        <p className="coding-note">No matching threads</p>
      )}
      <ErrorNotice error={query.error} retry={() => query.refetch()} />
      {query.hasNextPage && (
        <button
          type="button"
          disabled={query.isFetchingNextPage}
          onClick={() => void query.fetchNextPage()}
        >
          {filter ? "Search next page" : "More threads"}
        </button>
      )}
    </section>
  );
}

type Draft = { text: string; attachments?: Attachment[] };
type Submission = Draft & { key: string };

function Conversation({ target, id }: { target: Target; id: string }) {
  const path = threadPath(target.id, id);
  const cache = useQueryClient();
  const [draft, saveDraft] = useStoredSubmission<Draft>(
    `air-command-ssh-draft:${path}`,
  );
  const [pending, savePending] = useStoredSubmission<Submission>(
    `air-command-ssh-send:${path}`,
  );
  const upload = useAttachmentUpload(new Api(`/api/v1/${path}`), (file) => {
    saveDraft((previous) => ({
      text: previous?.text ?? "",
      attachments: [...(previous?.attachments ?? []), file],
    }));
  });
  const [latest, setLatest] = useState(pending?.key);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const scrollBox = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const displayed = useRef(false);
  const observedActivity = useRef(false);
  const readingKey = `air-command-reading:${path}`;
  const queryKey = ["ssh", "history", target.id, id];
  const history = useInfiniteQuery({
    queryKey,
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      sshApi.get<History>(path + pageQuery(pageParam), signal),
    getNextPageParam: (page) => page.next_cursor,
  });
  const status = useQuery({
    queryKey: ["ssh", "activity", target.id, id],
    queryFn: ({ signal }) => sshApi.get<Activity>(`${path}/activity`, signal),
    refetchInterval: 1500,
  });
  const operation = useQuery({
    queryKey: ["ssh", "operation", latest],
    enabled: !!latest,
    queryFn: ({ signal }) =>
      sshApi.get<Operation>(`operations/${latest}`, signal),
    refetchInterval: (query) => {
      const state = query.state.data?.state;
      return !state || ["pending", "queued", "running"].includes(state)
        ? 1000
        : false;
    },
  });
  const complete = operation.data?.state;
  useEffect(() => {
    if (complete && ["completed", "interrupted", "failed"].includes(complete))
      void cache.invalidateQueries({
        queryKey: ["ssh", "history", target.id, id],
      });
  }, [cache, target.id, id, complete]);
  useEffect(() => {
    if (!pending || pending.key !== latest) return;
    if (
      complete &&
      ["rejected", "completed", "interrupted", "failed"].includes(complete)
    ) {
      savePending(null);
      if (complete !== "rejected") saveDraft(null);
    }
  }, [complete, latest, pending, saveDraft, savePending]);
  const send = useMutation({
    mutationFn: (input: Submission) => write<Operation>(`${path}/turns`, input),
    onSuccess: (result, input) => {
      if (result.state === "uncertain") return;
      if (result.state === "rejected") {
        savePending(null);
        return;
      }
      setLatest(input.key);
      if (result.state === "completed") {
        savePending(null);
        saveDraft(null);
      }
    },
  });
  const thread = history.data?.pages[0]?.thread;
  const text = pending?.text ?? draft?.text ?? "";
  const attachments = (pending ?? draft)?.attachments ?? [];
  const running = ["running", "active", "pending", "queued"].includes(
    status.data?.state ?? "",
  );
  useEffect(() => {
    if (thread && !thread.archived) rememberThread("ssh", target.id, id);
  }, [thread, target.id, id]);
  useEffect(() => {
    if (!status.data) return;
    const previous = observedActivity.current;
    observedActivity.current = running;
    if (previous && !running)
      void cache.invalidateQueries({ queryKey: ["ssh", "history", target.id, id] });
  }, [status.data, running, cache, target.id, id]);
  useLayoutEffect(() => {
    const box = scrollBox.current;
    if (!box || !history.data) return;
    if (!displayed.current) {
      displayed.current = true;
      const position = savedReadingPosition(readingKey);
      if (position) {
        following.current = false;
        restorePosition(box, position);
        return;
      }
    }
    if (following.current) box.scrollTop = box.scrollHeight;
  }, [history.data, readingKey, running, status.data?.reply]);
  const messages = (history.data?.pages ?? [])
    .slice()
    .reverse()
    .flatMap((page) => page.items);
  return (
    <>
      <header className="coding-thread-heading">
        <div className="coding-thread-title">
          <span className="coding-location">
            {target.label} · {tool(target)}
          </span>
          <h2>{thread?.title ?? "Conversation"}</h2>
        </div>
        {thread && (
          <button
            type="button"
            disabled={running}
            onClick={() => setSettingsOpen(true)}
          >
            Thread settings
          </button>
        )}
      </header>
      {thread && settingsOpen && (
        <ThreadSettings
          key={thread.revision ?? 0}
          target={target}
          thread={thread}
          close={() => setSettingsOpen(false)}
          saved={() => {
            void cache.invalidateQueries({
              queryKey: ["ssh", "directory", target.id],
            });
            void cache.invalidateQueries({ queryKey });
            setSettingsOpen(false);
          }}
        />
      )}
      <div className="coding-transcript">
        <div
          className="coding-history"
          tabIndex={0}
          ref={scrollBox}
          onScroll={(event) => {
            const box = event.currentTarget;
            following.current = box.scrollHeight - box.scrollTop - box.clientHeight < 48;
            if (following.current) sessionStorage.removeItem(readingKey);
            else sessionStorage.setItem(readingKey, JSON.stringify(readingPosition(box)));
          }}
        >
          <ErrorNotice error={history.error} retry={() => history.refetch()} />
          {history.hasNextPage && (
            <button
              type="button"
              disabled={history.isFetchingNextPage}
              onClick={() => void history.fetchNextPage()}
            >
              Earlier messages
            </button>
          )}
          <div className="coding-messages">
            {messages.map((message) => (
              <article
                key={message.id}
                id={`${path}/${message.id}`}
                className="coding-message"
                data-role={message.role === "user" ? "prompt" : "reply"}
              >
                {message.role === "user" ? (
                  <div className="coding-message-text">{message.text}</div>
                ) : (
                  <div className="coding-markdown">
                    <Markdown remarkPlugins={[remarkGfm]}>
                      {message.text}
                    </Markdown>
                  </div>
                )}
                {message.work && (
                  <div className="coding-work">
                    <WorkEvidencePanel
                      api={sshApi}
                      path={`${path}/work/${message.work.request_id}`}
                      work={message.work}
                    />
                  </div>
                )}
              </article>
            ))}
            {running && (
              <article className="coding-message" aria-label="Live reply">
                <Markdown remarkPlugins={[remarkGfm]}>
                  {status.data?.reply || "Working…"}
                </Markdown>
              </article>
            )}
          </div>
        </div>
      </div>
      {thread && (
        <LiveControls
          activity={status.data}
          path={path}
          refresh={() => void status.refetch()}
        />
      )}
      {thread && (
        <form
          className="coding-composer coding-session-composer"
          onSubmit={(event) => {
            event.preventDefault();
            if ((!text.trim() && !attachments.length) || send.isPending || upload.isPending || (running && !pending)) return;
            const submission = pending ?? { text, attachments, key: commandKey() };
            savePending(submission);
            send.mutate(submission);
          }}
        >
          <textarea
            aria-label="Message"
            placeholder="Send a message…"
            value={text}
            readOnly={!!pending || thread.archived}
            onChange={(event) => saveDraft({ text: event.target.value, attachments })}
          />
          <AttachmentList
            attachments={attachments}
            disabled={!!pending || thread.archived}
            remove={(index) => saveDraft({ text, attachments: attachments.filter((_, i) => i !== index) })}
          />
          <div className="coding-composer-actions">
            <AttachmentPicker compact upload={upload} disabled={!!pending || thread.archived || attachments.length >= 32} />
            <span className="coding-role">{thread.workspace}</span>
            <button
              className="primary"
              type="submit"
              disabled={
                thread.archived ||
                (!text.trim() && !attachments.length) ||
                send.isPending ||
                upload.isPending ||
                (running && !pending)
              }
            >
              {pending && !send.isPending ? "Check send" : "Send"}
            </button>
          </div>
          {send.error && <p role="alert">{send.error.message}</p>}
          {upload.error && <p role="alert">{upload.error.message}</p>}
          {(operation.data?.message ?? send.data?.message) && (
            <p role="status">{operation.data?.message ?? send.data?.message}</p>
          )}
        </form>
      )}
    </>
  );
}

function ThreadSettings({
  target,
  thread,
  close,
  saved,
}: {
  target: Target;
  thread: RemoteThread;
  close: () => void;
  saved: () => void;
}) {
  const [title, setTitle] = useState(thread.title);
  const [model, setModel] = useState(thread.model ?? "");
  const [effort, setEffort] = useState(thread.effort ?? "");
  const [old, setArchived] = useState(thread.archived);
  const save = useMutation({
    mutationFn: () =>
      sshApi.request(threadPath(target.id, thread.id), {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          revision: thread.revision ?? 0,
          title: title.trim() !== thread.title ? title.trim() : undefined,
          model: model !== (thread.model ?? "") ? model : undefined,
          effort: effort !== (thread.effort ?? "") ? effort : undefined,
          archived: old !== thread.archived ? old : undefined,
        }),
      }),
    onSuccess: saved,
  });
  const changed =
    title.trim() !== thread.title ||
    model !== (thread.model ?? "") ||
    effort !== (thread.effort ?? "") ||
    old !== thread.archived;
  return (
    <Dialog title="Thread settings" close={close}>
      <form
        className="coding-new-thread"
        onSubmit={(event) => {
          event.preventDefault();
          if (changed && !save.isPending) save.mutate();
        }}
      >
        <label>
          Thread name
          <input
            required
            maxLength={200}
            value={title}
            onChange={(event) => setTitle(event.target.value)}
          />
        </label>
        <SshModelFields
          target={target.id}
          model={model}
          effort={effort}
          setModel={setModel}
          setEffort={setEffort}
        />
        <label>
          <input
            type="checkbox"
            checked={old}
            onChange={(event) => setArchived(event.target.checked)}
          />
          {target.provider === "codex"
            ? "Archive thread in Codex"
            : "Hide thread in Air Command"}
        </label>
        {save.error && <p role="alert">{save.error.message}</p>}
        <div className="dialog-actions">
          <button type="button" onClick={close}>
            Close
          </button>
          <button
            type="submit"
            className="primary"
            disabled={save.isPending || !changed}
          >
            Save
          </button>
        </div>
      </form>
    </Dialog>
  );
}

type TurnControl = {
  key: string;
  turn_id: string;
  action: "steer" | "interrupt" | "answer";
  text?: string;
  request_id?: string;
  choice?: string;
};

function LiveControls({
  activity,
  path,
  refresh,
}: {
  activity: Activity | undefined;
  path: string;
  refresh: () => void;
}) {
  const [steer, setSteer] = useState("");
  const [retry, setRetry] = useState<TurnControl>();
  const execute = useMutation({
    mutationFn: (command: TurnControl) =>
      write<Operation>(`${path}/controls`, command),
    onSuccess: (result) => {
      if (result.state !== "uncertain") setRetry(undefined);
      if (result.state === "delivered") setSteer("");
      refresh();
    },
  });
  const id = activity?.turn_id;
  if (!id || !activity) return null;
  const disabled = execute.isPending || retry?.turn_id === id;
  const actions = activity.actions ?? [];
  function send(body: Omit<TurnControl, "key" | "turn_id">) {
    if (!id) return;
    const request = { ...body, key: commandKey(), turn_id: id };
    setRetry(request);
    execute.mutate(request);
  }
  return (
    <div className="coding-thread-actions" aria-label="Active turn controls">
      {activity.decisions.map(({ id, prompt }) => (
        <section key={id}>
          <h3>{prompt.title}</h3>
          {prompt.allow_text ? (
            <OpenCodeForm
              detail={prompt.detail}
              disabled={disabled}
              submit={(value) => send({ action: "answer", request_id: id, choice: value })}
            />
          ) : <p>{prompt.detail}</p>}
          {prompt.choices.map((choice) => (
            <button
              type="button"
              disabled={disabled}
              key={choice.id}
              onClick={() =>
                send({ action: "answer", request_id: id, choice: choice.id })
              }
            >
              {choice.label}
            </button>
          ))}
        </section>
      ))}
      {actions.includes("steer") && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (!disabled && steer.trim())
              send({ action: "steer", text: steer });
          }}
        >
          <input
            aria-label="Steer message"
            value={steer}
            onChange={(event) => setSteer(event.target.value)}
          />
          <button type="submit" disabled={disabled || !steer.trim()}>
            Steer
          </button>
        </form>
      )}
      {actions.includes("interrupt") && (
        <button
          type="button"
          disabled={disabled}
          onClick={() => send({ action: "interrupt" })}
        >
          Interrupt
        </button>
      )}
      {retry && retry.turn_id === id && !execute.isPending && (
        <button type="button" onClick={() => execute.mutate(retry)}>
          Check control
        </button>
      )}
      {execute.error && <p role="alert">{execute.error.message}</p>}
      {execute.data?.message && <p role="status">{execute.data.message}</p>}
    </div>
  );
}

function OpenCodeForm({
  detail,
  disabled,
  submit,
}: {
  detail: string;
  disabled: boolean;
  submit: (value: string) => void;
}) {
  const [value, setValue] = useState("");
  return (
    <form onSubmit={(event) => {
      event.preventDefault();
      if (!disabled && value.trim()) submit(value);
    }}>
      <pre className="coding-excerpt">{detail}</pre>
      <label>
        Form response
        <textarea value={value} onChange={(event) => setValue(event.target.value)} />
      </label>
      <button type="submit" disabled={disabled || !value.trim()}>Submit form</button>
    </form>
  );
}
