import { WorkingLine } from "./appearance";
import { Api, ApiError, Dialog, ErrorNotice } from "@jet/ui";
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Reply } from "./reply";
import { useDirectory } from "./sessions";
import { FilePreview } from "./file-preview";
import { useTerminal } from "./dock";
import { BrowserPane } from "./browser-pane";
import { ArrowUp, GitBranch, Globe, PanelRightOpen, SlidersHorizontal, SquareSlash } from "lucide-react";
import { GitReview } from "./git-review";
import { ContextMeter, useThreadCommands } from "./thread-commands";
import { useNavigate } from "react-router-dom";
import { commandKey, useAttachmentUpload, useStoredSubmission } from "./coding-api";
import { AttachmentList, AttachmentPicker } from "./attachment-fields";
import { forgetThread, rememberThread } from "./inbox-selection";
import { WorkEvidencePanel } from "./work-evidence";
import { readingPosition, restorePosition, savedReadingPosition } from "./reading-position";
import type { Attachment } from "./models";
import {
  type Activity,
  type History,
  type Operation,
  type RemoteThread,
  type Target,
  address,
  routeLabel,
  pageQuery,
  sshApi,
  threadPath,
  threadUrl,
  tool,
  write,
} from "./ssh-api";
import { SshModelFields } from "./ssh-connections";

type Draft = { text: string; attachments?: Attachment[] };
type Submission = Draft & { key: string };

function useThreadRecovery(
  target: Target,
  id: string,
  thread: RemoteThread | undefined,
  unavailable: boolean,
) {
  const navigate = useNavigate();
  const directory = useDirectory(target, !!thread?.archived);
  const { refetch, threads } = directory;
  // A repeated cursor also stops pagination, but leaves an incomplete directory.
  const complete = directory.isFetchedAfterMount && directory.isSuccess &&
    !directory.isFetching && !directory.data.pages.at(-1)?.next_cursor;
  const wasListed = useRef(false);
  const lastCheck = useRef(0);
  useEffect(() => {
    if (unavailable && Date.now() - lastCheck.current >= 10_000) {
      lastCheck.current = Date.now();
      void refetch({ cancelRefetch: false });
    }
  }, [unavailable, refetch]);
  useEffect(() => {
    if (threads.some((item) => item.id === id)) {
      wasListed.current = true;
      return;
    }
    // Direct links and newly created threads may be readable before they're indexed.
    if (!complete || (!wasListed.current && !unavailable)) return;
    const next = threads.find((item) => item.workspace === thread?.workspace) ?? threads[0];
    forgetThread(target.id, id);
    void navigate(next ? threadUrl(target.id, next.id) : "/connections", { replace: true });
  }, [complete, threads, id, navigate, target.id, thread?.workspace, unavailable]);
}

export default function Conversation({ target, id, preferences }: { target: Target; id: string; preferences: () => void }) {
  const path = threadPath(target.id, id);
  const terminal = useTerminal(path, target.transport !== "paired" && !!target.session_id);
  const navigate = useNavigate();
  const editor = useRef<HTMLTextAreaElement>(null);
  const [file, setFile] = useState<string>();
  const [review, setReview] = useState(false);
  const [browser, showBrowser] = useState<"open"|"hidden">();
  const hideBrowser = useCallback(() => showBrowser(value => value && "hidden"), []);
  const closeReview = useCallback(() => setReview(false), []);
  const [collapsed, setCollapsed] = useState(false);
  const openFile = useCallback((name: string) => {
    setReview(false);
    hideBrowser();
    setFile(name);
    setCollapsed(false);
  }, [hideBrowser]);
  const collapse = useCallback(() => setCollapsed(true), []);
  const cache = useQueryClient();
  const [draft, saveDraft] = useStoredSubmission<Draft>(
    `jet-ssh-draft:${path}`,
  );
  const [pending, savePending] = useStoredSubmission<Submission>(
    `jet-ssh-send:${path}`,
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
  const lastActivity = useRef<{ running: boolean; revision?: string }>({ running: false });
  const readingKey = `jet-reading:${path}`;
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
    if (complete && !["uncertain", "pending"].includes(complete)) {
      savePending(null);
      if (complete !== "rejected") saveDraft(null);
    }
  }, [complete, latest, pending, saveDraft, savePending]);
  const send = useMutation({
    mutationFn: (input: Submission) => write<Operation>(`${path}/turns`, input),
    onSuccess: (result, input) => {
      setLatest(input.key);
      void cache.invalidateQueries({ queryKey: ["ssh", "activity", target.id, id] });
      if (["uncertain", "pending"].includes(result.state)) return;
      savePending(null);
      if (result.state !== "rejected") saveDraft(null);
    },
    onError: (error) => {
      if (error instanceof ApiError && [400, 409, 422].includes(error.status))
        savePending(null);
    },
  });
  const thread = history.data?.pages[0]?.thread;
  const text = pending?.text ?? draft?.text ?? "";
  const attachments = (pending ?? draft)?.attachments ?? [];
  const running = ["running", "active", "pending", "queued", "inProgress"].includes(
    status.data?.state ?? "",
  );
  const needsInput = !!status.data?.waiting_for_input || !!status.data?.decisions?.length;
  const commands = useThreadCommands({
    path, text: pending ? "" : text, running, attached: !!attachments.length, openFile,
    change: (value) => {
      saveDraft(value || attachments.length ? { text: value, attachments } : null);
      editor.current?.focus();
    },
    complete: (fork) => {
      if (fork) {
        void cache.invalidateQueries({ queryKey: ["ssh", "directory", target.id] });
        void navigate(threadUrl(target.id, fork.id));
      } else {
        void status.refetch();
        void history.refetch();
      }
    }
  });
  const viewOnly = running && !status.data?.actions?.includes("send");
  const canSubmit = thread && !thread.archived && !send.isPending && !upload.isPending &&
    (commands.isCommand ? commands.canRun : (text.trim() || attachments.length) && (pending || !viewOnly));
  useEffect(() => {
    if (thread && !thread.archived) rememberThread(target.id, id);
  }, [thread, target.id, id]);
  useThreadRecovery(target, id, thread, history.isError || status.isError);
  useEffect(() => {
    // Coalesce revisions while a slow SSH history fetch is in flight.
    if (!status.data || history.isFetching) return;
    const previous = lastActivity.current;
    const revision = status.data.observed_revision ?? status.data.input_revision;
    lastActivity.current = { running, revision };
    if ((previous.running && !running) || previous.revision !== revision)
      void cache.invalidateQueries({ queryKey: ["ssh", "history", target.id, id] });
  }, [status.data, running, history.isFetching, cache, target.id, id]);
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
    <div className="conversation-split">
      <div className="coding-thread">
      <header className="coding-thread-heading">
        <div className="coding-thread-title">
          <span className="coding-location">
            {address(target)} · {tool(target)} · {routeLabel(target)}
          </span>
          <h2>{thread?.title ?? "Conversation"}</h2>
        </div>
        {thread && terminal.button}
        {thread && <button type="button" title="Web preview" aria-label="Toggle browser" aria-pressed={browser==="open"}
          onClick={() => {
            setCollapsed(true);
            setReview(false);
            showBrowser(browser==="open" ? "hidden" : "open");
          }}><Globe size={16}/></button>}
        {thread && (
          <button type="button" aria-label="Review changes" title="Review changes" aria-pressed={review}
            onClick={() => {
              setCollapsed(true);
              hideBrowser();
              setReview(!review);
            }}><GitBranch size={16}/> <span>Changes</span></button>
        )}
        {thread && (
          <button
            type="button"
            disabled={running}
            aria-label="Thread settings"
            title="Thread settings"
            onClick={() => setSettingsOpen(true)}
          >
            <SlidersHorizontal size={16}/>
          </button>
        )}
        {!review && collapsed && file && (
          <button type="button" aria-label="Reopen file preview" title={file}
            onClick={() => {hideBrowser();setCollapsed(false);}}><PanelRightOpen size={17} /></button>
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
                  <Reply text={message.text} paths={message.work?.paths} openFile={openFile} />
                )}
                {message.work && (
                  <div className="coding-work">
                    <WorkEvidencePanel
                      api={sshApi}
                      path={`${path}/work/${message.work.request_id}`}
                      work={message.work}
                      openFile={openFile}
                    />
                  </div>
                )}
              </article>
            ))}
            {running && status.data?.reply && (
              <article className="coding-message" aria-label="Live reply">
                <Reply text={status.data.reply} openFile={openFile} />
              </article>
            )}
          </div>
        </div>
      </div>
      {(running || send.isPending) && (
        <WorkingLine
          preferences={preferences}
          start={status.data?.started_at_ms}
          paused={status.isError || needsInput}
          label={status.isError ? "Reconnecting" : needsInput
            ? "Needs input" : send.isPending && !running ? "Sending"
              : ["pending", "queued"].includes(status.data?.state ?? "") ? "Queued" : "Working"}
        />
      )}
      {thread && (
        <LiveControls
          activity={status.data}
          path={path}
          refresh={() => void status.refetch()}
        />
      )}
      {thread && commands.panel}
      {thread && (
        <form
          className="coding-composer coding-session-composer"
          onSubmit={(event) => {
            event.preventDefault();
            if (!canSubmit) return;
            if (commands.isCommand) return commands.submit();
            const submission = pending ?? { text, attachments, key: commandKey() };
            savePending(submission);
            send.mutate(submission);
          }}
        >
          {status.data?.queued_message && (
            <div className="queued-message" role="status">
              <strong>Queued</strong>
              <span>{status.data.queued_message}</span>
            </div>
          )}
          <textarea
            ref={editor}
            aria-label="Message"
            aria-controls={commands.selected ? "thread-commands" : undefined}
            aria-activedescendant={commands.selected}
            placeholder={thread.archived ? "Archived thread" : viewOnly ? "Working in another client · /btw to ask a side question" : "Send a message or type / for commands"}
            value={text}
            readOnly={!!pending || thread.archived}
            onKeyDown={commands.keyDown}
            onChange={(event) => commands.edit(event.target.value)}
          />
          <AttachmentList
            attachments={attachments}
            disabled={!!pending || thread.archived}
            remove={(index) => saveDraft({ text, attachments: attachments.filter((_, i) => i !== index) })}
          />
          <div className="coding-composer-actions">
            <AttachmentPicker compact upload={upload} disabled={!!pending || thread.archived || attachments.length >= 32} />
            {!text && !pending && !thread.archived && <button type="button" className="quiet command-trigger"
              aria-label="Thread commands" title="Thread commands (/)" onClick={() => commands.edit("/")}><SquareSlash size={16}/></button>}
            <span className="coding-role" title={thread.workspace}>{thread.workspace}</span>
            <ContextMeter usage={status.data?.context ?? history.data?.pages[0]?.context} />
            <button
              className="primary"
              type="submit"
              disabled={!canSubmit}
            >
              {commands.label ?? (pending && !send.isPending ? "Check send" : "Send")} <ArrowUp size={15}/>
            </button>
          </div>
          {commands.issue && <p className="command-hint" role="status">{commands.issue}</p>}
          {send.error && <p role="alert">{send.error.message}</p>}
          {upload.error && <p role="alert">{upload.error.message}</p>}
          {(operation.data?.message ?? send.data?.message) && (
            <p role="status">{operation.data?.message ?? send.data?.message}</p>
          )}
        </form>
      )}
      </div>
      {review ? <GitReview thread={path} close={closeReview} openFile={openFile} /> : file && (
        <FilePreview key={file} thread={path} path={file} openFile={openFile} collapse={collapse} collapsed={collapsed} />
      )}
      {browser && <BrowserPane hidden={browser==="hidden"} close={() => showBrowser(undefined)} />}
    </div>
    {terminal.tray}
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
          {target.connector.native_archive
            ? `Archive thread in ${tool(target)}`
            : "Hide thread in Jet"}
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
  action: "answer";
  request_id: string;
  choice: string;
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
  const [retry, setRetry] = useState<TurnControl>();
  const execute = useMutation({
    mutationFn: (command: TurnControl) =>
      write<Operation>(`${path}/controls`, command),
    onSuccess: (result) => {
      if (result.state !== "uncertain") setRetry(undefined);
      refresh();
    },
  });
  const id = activity?.turn_id;
  if (!id || !activity?.decisions.length) return null;
  const disabled = execute.isPending || retry?.turn_id === id;
  function send(body: Omit<TurnControl, "key" | "turn_id">) {
    if (!id) return;
    const request = { ...body, key: commandKey(), turn_id: id };
    setRetry(request);
    execute.mutate(request);
  }
  return (
    <div className="coding-thread-actions" aria-label="Turn requests">
      {activity.decisions.map(({ id, prompt }) => (
        <section key={id}>
          <h3>{prompt.title}</h3>
          {prompt.allow_text ? (
            <DecisionForm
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
      {retry && retry.turn_id === id && !execute.isPending && (
        <button type="button" onClick={() => execute.mutate(retry)}>
          Check answer
        </button>
      )}
      {execute.error && <p role="alert">{execute.error.message}</p>}
      {execute.data?.message && <p role="status">{execute.data.message}</p>}
    </div>
  );
}

function DecisionForm({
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
