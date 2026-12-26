import {
  Archive,
  Blocks,
  ChevronDown,
  CircleDot,
  Ellipsis,
  RadioTower,
  Folder,
  Laptop,
  MessageSquare,
  Plus,
  Search,
  Server,
  Settings2,
  SquarePen,
} from "lucide-react";
import { ErrorNotice } from "@jet/ui";
import { useInfiniteQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Link, NavLink } from "react-router-dom";
import {
  pageQuery,
  address,
  routeLabel,
  sessionName,
  sshApi,
  targetPath,
  threadUrl,
  tool,
  type Target,
  type RemoteThread,
  type ThreadPage,
} from "./ssh-api";

type Sessions = {
  targets: Target[];
  add: () => void;
  create: (id?: string) => void;
};

export function useDirectory(target: Target, archived: boolean) {
  const query = useInfiniteQuery({
    queryKey: ["ssh", "directory", target.id, archived],
    refetchInterval: 10_000,
    refetchOnWindowFocus: true,
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      sshApi.get<ThreadPage>(
        targetPath(target.id) + pageQuery(pageParam, archived),
        signal,
      ),
    getNextPageParam: (page, _pages, _cursor, cursors) =>
      page.next_cursor && !cursors.includes(page.next_cursor)
        ? page.next_cursor
        : undefined,
  });
  const { fetchNextPage, hasNextPage, isFetching, isError } = query;
  useEffect(() => {
    if (hasNextPage && !isFetching && !isError)
      void fetchNextPage({ cancelRefetch: false });
  }, [hasNextPage, isFetching, isError, fetchNextPage, query.data]);
  const threads = useMemo(() => {
    const unique = new Map(
      query.data?.pages.flatMap((page) =>
        page.items.map((thread) => [thread.id, thread] as const),
      ),
    );
    return [...unique.values()];
  }, [query.data]);
  return { ...query, threads };
}

function Route({ target, failed }: { target: Target; failed?: boolean }) {
  const name = failed ? "Offline" : routeLabel(target);
  return (
    <span
      className="session-route"
      title={target.active_route || name}
      data-offline={name === "Offline"}
    >
      {name}
    </span>
  );
}

function ThreadState({ thread }: { thread: RemoteThread }) {
  if (thread.waiting_for_decision)
    return (
      <CircleDot size={13} className="needs-input" aria-label="Needs input" />
    );
  if (thread.activity === "active")
    return <span className="thread-progress" role="img" aria-label="Working" />;
  return null;
}

export function SessionRail({
  targets,
  add,
  create,
  settings,
}: Sessions & { settings: () => void }) {
  const [filter, setFilter] = useState("");
  const [archived, setArchived] = useState(false);
  return (
    <aside className="coding-fleet" aria-label="Threads">
      <header className="coding-fleet-heading">
        <Link to="/connections" aria-label="Jet sessions" className="jet-brand">
          <svg
            aria-hidden
            viewBox="0 0 32 32"
            width="28"
            height="28"
            fill="currentColor"
          >
            <path d="M2 18 30 2 18 30l-3-11 9-11-12 9z" />
            <path opacity=".55" d="m6 29 7-10 1 5z" />
          </svg>
          Jet
        </Link>
        <button
          className="quiet"
          aria-label="Preferences"
          title="Preferences"
          onClick={settings}
        >
          <Settings2 size={17} />
        </button>
      </header>
      <nav className="host-nav" aria-label="Workspace">
        <button onClick={() => (targets.length ? create() : add())}>
          <SquarePen size={16} /> New thread
        </button>
        <NavLink to="/connections">
          <Server size={16} /> Sessions
        </NavLink>
        <button aria-label="Add session" title="Add session" onClick={add}>
          <Plus size={17} />
        </button>
        <NavLink to="/tools">
          <Blocks size={16} /> Tools
        </NavLink>
      </nav>
      <div className="host-filter">
        <label>
          <Search size={15} />
          <input
            type="search"
            aria-label="Find thread"
            placeholder="Search threads"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          />
        </label>
        <button
          className="quiet"
          aria-label="Archived threads"
          title="Archived threads"
          aria-pressed={archived}
          onClick={() => setArchived(!archived)}
        >
          <Archive size={16} />
        </button>
      </div>
      <div className="coding-inbox-content">
        {archived && <p className="coding-note">Archived threads</p>}
        {targets.map((target) => (
          <Directory
            key={target.id}
            target={target}
            filter={filter}
            archived={archived}
            create={create}
          />
        ))}
      </div>
    </aside>
  );
}

function Directory({
  target,
  archived,
  filter,
  create,
}: {
  target: Target;
  archived: boolean;
  filter: string;
  create: Sessions["create"];
}) {
  const [collapsed, collapse] = useState(false);
  const query = useDirectory(target, archived);
  const matches = query.threads.filter((thread) =>
    [
      target.label,
      address(target),
      tool(target),
      thread.title,
      thread.workspace,
    ]
      .join(" ")
      .toLowerCase()
      .includes(filter.trim().toLowerCase()),
  );
  const expanded = !!filter || !collapsed;
  return (
    <section className="host-directory" aria-label={sessionName(target)}>
      <div className="host-tool">
        <button
          aria-expanded={expanded}
          title={sessionName(target)}
          onClick={() => collapse(!collapsed)}
        >
          <ChevronDown size={14} aria-hidden />
          <span className="session-identity">
            <span>
              <strong>{tool(target)}</strong>
              <Route target={target} failed={query.isError} />
            </span>
            <span>{address(target)}</span>
          </span>
        </button>
        <button
          className="quiet"
          title="New thread"
          aria-label={"New thread on " + sessionName(target)}
          onClick={() => create(target.id)}
        >
          <Plus size={15} />
        </button>
      </div>
      {expanded && (
        <>
          {matches.map((thread) => (
            <NavLink
              key={thread.id}
              to={threadUrl(target.id, thread.id)}
              title={thread.title + " · " + thread.workspace}
            >
              <span>{thread.title}</span>
              <ThreadState thread={thread} />
            </NavLink>
          ))}
          {(query.isPending || query.isFetchingNextPage) && (
            <p>Loading threads…</p>
          )}
          {query.isSuccess && !matches.length && !query.hasNextPage && (
            <p>{filter ? "No matching threads" : "No threads yet"}</p>
          )}
          {query.isError && (
            <button
              className="quiet retry-session"
              onClick={() => void query.refetch()}
            >
              Retry connection
            </button>
          )}
        </>
      )}
    </section>
  );
}

export function SessionOverview({
  targets,
  add,
  create,
  manage,
}: Sessions & { manage: (id: string) => void }) {
  if (!targets.length)
    return (
      <div className="host-welcome">
        <svg
          aria-hidden
          viewBox="0 0 32 32"
          width="44"
          height="44"
          fill="currentColor"
        >
          <path d="M2 18 30 2 18 30l-3-11 9-11-12 9z" />
          <path opacity=".55" d="m6 29 7-10 1 5z" />
        </svg>
        <h1>Connect your first session</h1>
        <p>
          Use Codex or OpenCode on this computer, over SSH or with a pairing
          code. Your existing threads will appear here.
        </p>
        <button className="primary" onClick={add}>
          <Plus size={16} /> Connect a tool
        </button>
      </div>
    );
  return (
    <div className="host-overview">
      <header>
        <h1>Sessions</h1>
        <button className="primary" onClick={add}>
          <Plus size={16} /> Connect session
        </button>
      </header>
      {targets.map((target) => (
        <SessionThreads
          key={target.id}
          target={target}
          create={create}
          manage={manage}
        />
      ))}
    </div>
  );
}

function updatedAt(seconds: number) {
  const time = new Date(seconds * 1000);
  return time.toLocaleDateString() === new Date().toLocaleDateString()
    ? time.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })
    : time.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function SessionThreads({
  target,
  create,
  manage,
}: {
  target: Target;
  create: Sessions["create"];
  manage: (id: string) => void;
}) {
  const query = useDirectory(target, false);
  const route = routeLabel(target);
  const Icon =
    route === "Local" ? Laptop : route === "Jet Server" ? RadioTower : Server;
  const label = [
    target.alias,
    target.hostname,
    "Local",
    address(target),
  ].includes(target.label)
    ? ""
    : target.label;
  return (
    <article className="host-summary">
      <header>
        <div className="host-symbol">
          <Icon size={20} />
        </div>
        <div className="session-title">
          <h2>
            {label && label + " · "}
            {tool(target)} <Route target={target} failed={query.isError} />
          </h2>
          <span>
            {address(target)} ·{" "}
            {query.isPending
              ? "Connecting…"
              : query.threads.length +
                (query.hasNextPage ? "+" : "") +
                (query.threads.length === 1 ? " thread" : " threads")}
          </span>
        </div>
        <button
          className="quiet"
          aria-label={"Start a thread on " + sessionName(target)}
          onClick={() => create(target.id)}
        >
          <Plus size={15} />
          <span>New thread</span>
        </button>
        <button
          className="quiet"
          title="Session settings"
          aria-label={"Session settings for " + sessionName(target)}
          onClick={() => manage(target.id)}
        >
          <Ellipsis size={18} />
        </button>
      </header>
      <div className="host-threads">
        <ErrorNotice error={query.error} retry={() => query.refetch()} />
        {query.isSuccess && !query.threads.length && !query.hasNextPage && (
          <p>No open threads. Start a new thread in your project directory.</p>
        )}
        {query.threads.map((thread) => (
          <Link key={thread.id} to={threadUrl(target.id, thread.id)}>
            {thread.activity === "active" || thread.waiting_for_decision ? (
              <ThreadState thread={thread} />
            ) : (
              <MessageSquare size={15} />
            )}
            <strong>{thread.title}</strong>
            <span title={thread.workspace}>
              <Folder size={14} />
              {thread.workspace.split("/").filter(Boolean).at(-1) ||
                thread.workspace}
            </span>
            <time>{thread.updated ? updatedAt(thread.updated) : ""}</time>
          </Link>
        ))}
      </div>
    </article>
  );
}
