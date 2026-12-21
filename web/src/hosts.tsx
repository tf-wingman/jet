import {
  Archive,
  ChevronDown,
  CirclePlus,
  Folder,
  Laptop,
  MessageSquare,
  Plus,
  RefreshCw,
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
  sshApi,
  targetPath,
  threadUrl,
  tool,
  type Target,
  type ThreadPage,
} from "./ssh-api";

type Hosts = {
  targets: Target[];
  add: () => void;
  create: (id?: string) => void;
};

function groupHosts(targets: Target[]) {
  const groups = new Map<string, Target[]>();
  for (const target of targets) {
    const key = target.account + "@" + target.hostname;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(target);
  }
  return [...groups.values()];
}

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

function HostIcon({ target }: { target: Target }) {
  const Icon = target.transport === "local" ? Laptop : Server;
  return <Icon size={17} aria-hidden />;
}

export function HostRail({
  targets,
  add,
  create,
  settings,
}: Hosts & { settings: () => void }) {
  const [filter, setFilter] = useState("");
  const [archived, setArchived] = useState(false);
  return (
    <aside className="coding-fleet" aria-label="Threads">
      <header className="coding-fleet-heading">
        <Link to="/connections" aria-label="Jet hosts" className="jet-brand">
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
      <nav className="host-nav" aria-label="Connections">
        <button onClick={() => (targets.length ? create() : add())}>
          <SquarePen size={16} /> New thread
        </button>
        <Link to="/connections">
          <Server size={16} />
          Hosts
        </Link>
        <button onClick={add}>
          <CirclePlus size={16} /> Add host
        </button>
      </nav>
      <div className="host-filter">
        <label>
          <Search size={15} />
          <input
            type="search"
            aria-label="Find thread"
            placeholder="Find a thread"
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
        {groupHosts(targets).map((group) => (
          <section
            className="host-group"
            key={group[0].id}
            aria-label={group[0].label}
          >
            <h2>
              <HostIcon target={group[0]} />
              {group[0].label}
            </h2>
            {group.map((target) => (
              <Directory
                key={target.id}
                target={target}
                filter={filter}
                archived={archived}
                create={create}
              />
            ))}
          </section>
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
  create: Hosts["create"];
}) {
  const [collapsed, collapse] = useState(false);
  const query = useDirectory(target, archived);
  const matches = query.threads.filter((thread) =>
    [
      target.label,
      target.hostname,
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
    <div className="host-directory">
      <div className="host-tool">
        <button aria-expanded={expanded} onClick={() => collapse(!collapsed)}>
          <ChevronDown size={13} />
          {tool(target)} <span>{matches.length}</span>
        </button>
        <button
          className="quiet"
          title="New thread"
          aria-label={"New thread on " + target.label + " with " + tool(target)}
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
              {thread.title}
            </NavLink>
          ))}
          {(query.isPending || query.isFetchingNextPage) && (
            <p>Loading threads…</p>
          )}
          {query.isSuccess && !matches.length && !query.hasNextPage && (
            <p>{filter ? "No matching threads" : "No threads yet"}</p>
          )}
          <ErrorNotice error={query.error} retry={() => query.refetch()} />
        </>
      )}
    </div>
  );
}

export function HostOverview({ targets, add, create }: Hosts) {
  return (
    <div className="host-overview">
      <header>
        <h1>Hosts</h1>
        <button className="primary" onClick={add}>
          <Plus size={16} /> Connect host
        </button>
      </header>
      {!targets.length && (
        <div className="host-welcome">
          <Laptop size={34} />
          <h2>Where do you work?</h2>
          <p>
            Connect a coding tool on this machine or a remote SSH host to see
            its threads here.
          </p>
          <button onClick={add}>Choose a host</button>
        </div>
      )}
      {groupHosts(targets).map((group) => (
        <article key={group[0].id} className="host-summary">
          <header>
            <div className="host-symbol">
              <HostIcon target={group[0]} />
            </div>
            <div>
              <h2>{group[0].label}</h2>
              <code>
                {group[0].account}@{group[0].hostname}
              </code>
            </div>
          </header>
          {group.map((target) => (
            <HostThreads key={target.id} target={target} create={create} />
          ))}
        </article>
      ))}
    </div>
  );
}

function HostThreads({
  target,
  create,
}: {
  target: Target;
  create: Hosts["create"];
}) {
  const query = useDirectory(target, false);
  return (
    <div className="host-threads">
      <header>
        <span className="host-state" data-state={query.status}>
          {query.isPending
            ? "Connecting"
            : query.isError
              ? "Unavailable"
              : "Connected"}
        </span>
        <strong>{tool(target)}</strong>
        <span>
          {target.transport === "local" ? "Local" : "SSH"} ·{" "}
          {query.threads.length}
          {query.hasNextPage ? "+" : ""} threads
        </span>
        <button
          className="quiet"
          aria-label={"Refresh " + target.label}
          onClick={() => void query.refetch()}
          disabled={query.isFetching}
        >
          <RefreshCw size={14} />
        </button>
        <button onClick={() => create(target.id)}>
          <Plus size={14} /> Start thread
        </button>
      </header>
      <ErrorNotice error={query.error} retry={() => query.refetch()} />
      {query.isSuccess && !query.threads.length && !query.hasNextPage && (
        <p>No open threads. Start a thread in your project directory.</p>
      )}
      {query.threads.map((thread) => (
        <Link key={thread.id} to={threadUrl(target.id, thread.id)}>
          <MessageSquare size={15} />
          <strong>{thread.title}</strong>
          <Folder size={14} />
          <span title={thread.workspace}>
            {thread.workspace.split("/").filter(Boolean).at(-1) ||
              thread.workspace}
          </span>
        </Link>
      ))}
    </div>
  );
}
