import {
  ConnectionScope,
  Dialog,
  ErrorNotice,
  useConnection,
  type Page,
} from "@air-command/ui";
import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Instance } from "./models";
import { rememberThread } from "./inbox-selection";
import { NewThread } from "./new-thread";
import { pageQuery, sshApi, write } from "./ssh-api";
import { Thread } from "./thread";

export type Cluster = {
  id: string;
  label: string;
  provider: "wingman";
  formation: boolean;
  file_store: boolean;
  legacy_endpoints?: string[];
  deployment?: string | null;
};
export const clusterKey = ["clusters"];

type EndpointForm = {
  label: string;
  hangar: string;
  formation?: string;
  file_store?: string;
  ca_file?: string;
};

function base(cluster: string, service: string) {
  return `clusters/${encodeURIComponent(cluster)}/${service}`;
}

export function clusterUrl(cluster: string, instance: string) {
  return `/clusters/${encodeURIComponent(cluster)}/threads/${encodeURIComponent(instance)}`;
}

export function AddCluster({
  close,
  saved,
}: {
  close: () => void;
  saved: () => void;
}) {
  const [verified, setVerified] = useState<EndpointForm>();
  const mutation = useMutation({
    mutationFn: (settings: EndpointForm) =>
      write<Cluster>(verified ? "clusters" : "clusters/probe", settings),
  });

  return (
    <Dialog title="Add Wingman cluster" close={close}>
      <form
        className="coding-new-thread"
        onChange={() => setVerified(undefined)}
        onSubmit={(event) => {
          event.preventDefault();
          if (mutation.isPending) return;
          const data = new FormData(event.currentTarget);
          const get = (name: string) => String(data.get(name) ?? "").trim();
          const settings = {
            label: get("label"),
            hangar: get("hangar"),
            formation: get("formation") || undefined,
            file_store: get("file_store") || undefined,
            ca_file: get("ca_file") || undefined,
          };
          mutation.mutate(settings, {
            onSuccess: () => {
              if (verified) saved();
              else setVerified(settings);
            },
          });
        }}
      >
        <fieldset disabled={mutation.isPending}>
          <label>
            Cluster name
            <input name="label" required maxLength={100} />
          </label>
          <label>
            Hangar API URL
            <input name="hangar" type="url" required />
          </label>
          <label>
            Formation API URL
            <input name="formation" type="url" />
          </label>
          <label>
            File Store API URL
            <input name="file_store" type="url" />
          </label>
          <label>
            CA file on this computer
            <input name="ca_file" />
          </label>
        </fieldset>
        {verified && <p role="status">Cluster identity verified.</p>}
        {mutation.error && <p role="alert">{mutation.error.message}</p>}
        <div className="dialog-actions">
          <button type="button" onClick={close}>
            Close
          </button>
          <button
            type="submit"
            disabled={mutation.isPending}
            className="primary"
          >
            {mutation.isPending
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

export function ClusterThreads({
  cluster,
  filter,
  archived,
}: {
  cluster: Cluster;
  filter: string;
  archived: boolean;
}) {
  const query = useInfiniteQuery({
    queryKey: ["cluster-inbox", cluster.id, archived],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) => {
      const params = pageQuery(pageParam);
      const query = `lifecycle=${archived ? "ended" : "open"}${params ? "&" + params.slice(1) : ""}`;
      return sshApi.get<Page<Instance>>(
        `${base(cluster.id, "hangar")}/instances?${query}`,
        signal,
      );
    },
    getNextPageParam: (page) => page.next_cursor,
  });
  const threads = query.data?.pages.flatMap((page) => page.items) ?? [];
  const matches = threads.filter((thread) =>
    `${cluster.label} ${thread.label} ${thread.workspace} ${thread.node.label} ${thread.connector}`
      .toLowerCase()
      .includes(filter.trim().toLowerCase()),
  );
  return (
    <section className="coding-inbox-group" aria-label={cluster.label}>
      <h2>{cluster.label} · Wingman</h2>
      <ul className="coding-inbox-threads">
        {matches.map((thread) => (
          <li key={thread.id}>
            <Link to={clusterUrl(cluster.id, thread.id)}>
              <strong>{thread.label}</strong>
              <span>
                {thread.node.label ?? thread.node.id} · {thread.workspace}
              </span>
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

function ClusterScope({
  cluster,
  children,
}: {
  cluster: Cluster;
  children: ReactNode;
}) {
  const endpoint = (service: string) =>
    new URL(`/api/v1/${base(cluster.id, service)}`, window.location.origin)
      .href;
  return (
    <ConnectionScope
      endpoint={endpoint("hangar")}
      secondary={{
        formation: cluster.formation ? endpoint("formation") : undefined,
        file_store: cluster.file_store ? endpoint("file_store") : undefined,
      }}
    >
      {children}
    </ConnectionScope>
  );
}

export function NewClusterThread({
  cluster,
  close,
  opened,
}: {
  cluster: Cluster;
  close: () => void;
  opened: (id: string) => void;
}) {
  return (
    <ClusterScope cluster={cluster}>
      <NewThread close={close} opened={opened} />
    </ClusterScope>
  );
}

export function ClusterConversation({
  cluster,
  id,
}: {
  cluster: Cluster;
  id: string;
}) {
  return (
    <ClusterScope cluster={cluster}>
      <Conversation id={id} cluster={cluster} />
    </ClusterScope>
  );
}

function Conversation({ id, cluster }: { id: string; cluster: Cluster }) {
  const { api } = useConnection();
  const query = useQuery({
    queryKey: [api.base, `instances/${id}`],
    queryFn: ({ signal }) =>
      api.get<Instance>(`instances/${encodeURIComponent(id)}`, signal),
    refetchInterval: ({ state }) =>
      state.data?.status === "provisioning" ? 1200 : false,
  });
  const thread = query.data;
  useEffect(() => {
    if (thread && !thread.ended_at) rememberThread("cluster", cluster.id, id);
  }, [thread, cluster.id, id]);
  return (
    <>
      <header className="coding-thread-heading">
        <div className="coding-thread-title">
          <span className="coding-location">{cluster.label} · Wingman</span>
          <h2>{thread?.label ?? "Conversation"}</h2>
        </div>
      </header>
      <ErrorNotice error={query.error} retry={() => query.refetch()} />
      {thread && <Thread instance={thread} />}
    </>
  );
}
