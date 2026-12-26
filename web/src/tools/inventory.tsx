import { useMutation, useQuery } from "@tanstack/react-query";
import { ErrorNotice } from "@jet/ui";
import { sshApi, type Target } from "../ssh-api";
import { readSkill } from "./skill";
import { kinds, type Assignment, type Tool } from "./types";

type Inventory = {
  items: {
    kind: Tool["kind"];
    name: string;
    enabled: boolean;
    local?: boolean;
  }[];
  warning: string | null;
  lane_helper: boolean;
};

type Props = {
  base: string;
  target: Target;
  items: Assignment[];
  edit: (item: Assignment) => void;
};

export function Inventory({ base, target, items, edit }: Props) {
  const { provider } = target;
  function setup(kind: "lane" | "mcp", nativeName: string) {
    const name = nativeName
      .replace(/([a-z0-9])([A-Z])/g, "$1-$2")
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, "-")
      .replace(/^[^a-z]+/, "")
      .slice(0, 48);
    const existing = items.find(({ tool }) =>
      tool.kind === "plugin"
        ? tool.contributes.some((row) => row.kind === kind && row.name === name)
        : tool.kind === kind && tool.name === name,
    );
    if (existing) return edit(existing);
    // Provider commands, arguments and endpoints can include secret values.
    edit({
      sessions: [target.session_id],
      enabled: true,
      tool:
        kind === "lane"
          ? { kind, name }
          : {
              kind,
              name,
              argv: [],
              url: "",
              env: {},
              token: null,
              approval: "ask",
            },
    });
  }
  function manage(identifier: string, active: boolean) {
    if (provider !== "codex" && provider !== "opencode") return;
    const existing = items.find(
      ({ tool }) =>
        tool.kind === "provider" &&
        tool.provider === provider &&
        tool.identifier === identifier,
    );
    edit(
      existing ?? {
        sessions: [target.session_id],
        enabled: true,
        tool: { kind: "provider", name: "", provider, identifier, active },
      },
    );
  }
  const inventory = useQuery({
    queryKey: ["tools", "inventory", base],
    enabled: false,
    queryFn: ({ signal }) => sshApi.get<Inventory>(base + "/inventory", signal),
  });
  const data = inventory.data;
  const review = useMutation({
    gcTime: 0,
    mutationFn: async (name: string) => {
      const { content } = await sshApi.get<{ content: string }>(
        base + "/inventory/skills/" + encodeURIComponent(name),
      );
      return readSkill(new File([content], "SKILL.md"));
    },
  });
  function reviewSkill(name: string) {
    review.mutate(name, {
      onSuccess: (skill) => {
        edit({
          enabled: true,
          sessions: [target.session_id],
          tool: { kind: "skill", ...skill },
        });
        review.reset();
      },
    });
  }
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
      {review.error && <p role="alert">{review.error.message}</p>}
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
                <small>
                  {item.local ? "Local plugin script" : kinds[item.kind]}
                </small>
              </span>
              <small>{item.enabled ? "Configured" : "Disabled"}</small>
              {(item.kind === "mcp" || item.kind === "lane") && (
                <button
                  aria-label={"Set up " + item.name + " in Jet"}
                  onClick={() =>
                    setup(item.kind === "lane" ? "lane" : "mcp", item.name)
                  }
                >
                  Set up
                </button>
              )}
              {item.kind === "skill" && (
                <button
                  aria-label={"Review " + item.name + " skill in Jet"}
                  disabled={review.isPending}
                  onClick={() => reviewSkill(item.name)}
                >
                  {review.isPending && review.variables === item.name
                    ? "Reading…"
                    : "Review"}
                </button>
              )}
              {item.kind === "provider" && !item.local && (
                <button
                  aria-label={"Manage " + item.name + " in Jet"}
                  onClick={() => manage(item.name, item.enabled)}
                >
                  Manage
                </button>
              )}
            </div>
          ))}
        </>
      )}
    </>
  );
}
