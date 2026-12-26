import { useQuery } from "@tanstack/react-query";
import { ErrorNotice } from "@jet/ui";
import { sshApi } from "../ssh-api";
import { kinds, type Tool } from "./types";

type Inventory = {
  items: { kind: Tool["kind"]; name: string; enabled: boolean }[];
  warning: string | null;
  lane_helper: boolean;
};

export function Inventory({ base }: { base: string }) {
  const inventory = useQuery({
    queryKey: ["tools", "inventory", base],
    enabled: false,
    queryFn: ({ signal }) => sshApi.get<Inventory>(base + "/inventory", signal),
  });
  const data = inventory.data;
  return (
    <>
      <div className="tool-toolbar">
        <h2>Provider settings</h2>
        <button
          onClick={() => void inventory.refetch()}
          disabled={inventory.isFetching}
        >
          {inventory.isFetching
            ? "Reading…"
            : data
              ? "Refresh inventory"
              : "Discover tools"}
        </button>
      </div>
      <p className="muted">
        Read configured tool names on this account. Native settings stay intact.
      </p>
      <ErrorNotice error={inventory.error} retry={() => inventory.refetch()} />
      {data && (
        <>
          {data.warning && <p role="alert">{data.warning}</p>}
          <small>
            {data.lane_helper
              ? "chrome-lane available"
              : "chrome-lane unavailable on this host"}
          </small>
          {!data.items.length && (
            <p className="muted">No provider tools found.</p>
          )}
          {data.items.map((item, index) => (
            <div key={index} className="tool-row">
              <span>
                <strong>{item.name}</strong>
                <small>{kinds[item.kind]}</small>
              </span>
              <small>{item.enabled ? "Configured" : "Disabled"}</small>
            </div>
          ))}
        </>
      )}
    </>
  );
}
