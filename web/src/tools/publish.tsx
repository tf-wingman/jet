import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { ErrorNotice } from "@jet/ui";
import { sshApi, write } from "../ssh-api";

type Result = {
  id: string;
  label: string;
  synced: boolean;
  missing?: string[];
};

export function Publish({ revision }: { revision: number }) {
  const cache = useQueryClient();
  const pending = useQuery({
    queryKey: ["tools", "pending", revision],
    queryFn: ({ signal }) =>
      sshApi.get<{ profiles: string[] }>("tools/pending", signal),
    refetchOnWindowFocus: true,
  });
  const sync = useMutation({
    mutationFn: () => write<{ profiles: Result[] }>("tools/sync", {}),
    onSuccess: async () => {
      await Promise.all([
        cache.invalidateQueries({ queryKey: ["tools", "pending"] }),
        cache.invalidateQueries({ queryKey: ["tools", "status"] }),
      ]);
    },
  });
  const count = pending.data?.profiles?.length || 0;
  const results = sync.data?.profiles ?? [];
  return (
    <>
      <ErrorNotice error={pending.error} retry={() => pending.refetch()} />
      {count > 0 && (
        <div className="tool-row tool-sync">
          <span>
            <strong>
              {count === 1 ? "1 profile changed" : count + " profiles changed"}
            </strong>
            <small>Jet also syncs changes when you start a turn.</small>
          </span>
          <button disabled={sync.isPending} onClick={() => sync.mutate()}>
            <RefreshCw size={14} />
            {sync.isPending ? "Syncing…" : "Sync changes"}
          </button>
        </div>
      )}
      {sync.error && <p role="alert">{sync.error.message}</p>}
      {results.length > 0 && !count && (
        <p role="status" className="muted">
          Changes synced.
        </p>
      )}
      {results.map((result) =>
        !result.synced || result.missing?.length ? (
          <p role="alert" key={result.id}>
            {result.label} ·{" "}
            {result.synced
              ? "Add credentials in Sessions for " + result.missing?.join(", ")
              : "Could not sync. Check the connection in Sessions and retry."}
          </p>
        ) : null,
      )}
    </>
  );
}
