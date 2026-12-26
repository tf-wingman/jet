import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Blocks,
  BookOpen,
  Cable,
  Globe,
  Package,
  Plus,
  Search,
} from "lucide-react";
import { ApiError, ErrorNotice } from "@jet/ui";
import { sshApi } from "../ssh-api";
import { Editor } from "./editor";
import { ToolSessions } from "./sessions";
import { Publish } from "./publish";
import { kinds, type Assignment, type Library } from "./types";
import "./tools.css";

const icons = {
  mcp: Cable,
  skill: BookOpen,
  lane: Globe,
  provider: Blocks,
  plugin: Package,
};
const libraryKey = ["tools", "library"];

function scope(item: Assignment) {
  if (!item.enabled) return "Disabled";
  const count = item.sessions.length;
  return count
    ? count + (count === 1 ? " session" : " sessions")
    : "Unassigned";
}

export default function Tools() {
  const [filter, setFilter] = useState("");
  const [sessions, showSessions] = useState(false);
  const [draft, setDraft] = useState<{ item: Assignment; base: Library }>();
  const cache = useQueryClient();
  const library = useQuery({
    queryKey: libraryKey,
    queryFn: ({ signal }) => sshApi.get<Library>("tools", signal),
  });
  function edit(item?: Assignment) {
    setDraft(item && library.data ? { item, base: library.data } : undefined);
  }
  // A background refresh must never attach a newer revision to a stale edit.
  const editing = draft?.item;
  const base = draft?.base ?? library.data;
  const save = useMutation({
    mutationFn: async (items: Assignment[]) =>
      (
        await sshApi.request<Library>("tools", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...base, items }),
        })
      ).data,
    onSuccess: (value) => {
      cache.setQueryData(libraryKey, value);
      void cache.invalidateQueries({ queryKey: ["tools", "status"] });
      edit(undefined);
    },
  });
  const items = base?.items ?? [];
  const adding = !!editing && !items.includes(editing);
  const conflict = save.error instanceof ApiError && save.error.status === 409;
  const shown = items.filter(({ tool }) =>
    (tool.name + " " + kinds[tool.kind])
      .toLowerCase()
      .includes(filter.trim().toLowerCase()),
  );
  return (
    <section className="jet-tools" aria-label="Jet tools">
      <header>
        <h1>Tools</h1>
        <button
          className="primary"
          disabled={!library.data || save.isPending}
          onClick={() => {
            save.reset();
            edit({
              enabled: true,
              sessions: [],
              tool: { kind: "skill", name: "", description: "", body: "" },
            });
          }}
        >
          <Plus size={16} /> Add tool
        </button>
      </header>
      <ErrorNotice error={library.error} retry={() => library.refetch()} />
      {editing && (
        <Editor
          item={editing}
          adding={adding}
          error={save.error}
          conflict={conflict}
          busy={save.isPending}
          close={() => {
            if (conflict) void library.refetch();
            save.reset();
            edit(undefined);
          }}
          save={(value) => {
            if (adding && value) {
              setFilter("");
              save.mutate([...items, value]);
            } else
              save.mutate(
                items.flatMap((row) =>
                  row.tool.name !== editing.tool.name
                    ? [row]
                    : value
                      ? [value]
                      : [],
                ),
              );
          }}
        />
      )}
      {!editing && save.error && (
        <div role="alert">
          {save.error.message}{" "}
          <button
            onClick={() => {
              save.reset();
              void library.refetch();
            }}
          >
            Reload library
          </button>
        </div>
      )}
      {library.isPending && <p role="status">Loading tools…</p>}
      {library.data && (
        <>
          <div className="tool-toolbar">
            <nav aria-label="Tool settings">
              <button
                aria-pressed={!sessions}
                onClick={() => showSessions(false)}
              >
                Library
              </button>
              <button
                aria-pressed={sessions}
                onClick={() => showSessions(true)}
              >
                Sessions
              </button>
            </nav>
            {!sessions && !!items.length && (
              <label>
                <Search size={15} />
                <input
                  type="search"
                  aria-label="Filter tools"
                  placeholder="Filter tools"
                  value={filter}
                  onChange={(event) => setFilter(event.target.value)}
                />
              </label>
            )}
          </div>
          {sessions && (
            <ToolSessions
              library={library.data}
              busy={save.isPending}
              save={(items) => save.mutate(items)}
              edit={(item) => {
                save.reset();
                edit(item);
              }}
            />
          )}
          {!sessions && (
            <Publish
              key={library.data.revision}
              revision={library.data.revision}
            />
          )}
          {!sessions && !shown.length && (
            <p className="muted">
              {items.length
                ? "No matching tools."
                : "Your library is empty. Tools are only available to the sessions you choose."}
            </p>
          )}
          {!sessions &&
            shown.map((item) => {
              const { tool } = item;
              const Icon = icons[tool.kind];
              return (
                <div className="tool-row" key={tool.name}>
                  <Icon size={19} />
                  <button
                    className="tool-link"
                    aria-label={"Edit " + tool.name}
                    onClick={() => {
                      save.reset();
                      edit(item);
                    }}
                  >
                    <strong>{tool.name}</strong>
                    <small>
                      {kinds[tool.kind]}
                      {tool.kind === "provider" &&
                        " · " +
                          tool.provider +
                          (tool.active ? " · enable" : " · disable")}
                    </small>
                  </button>
                  <small>{scope(item)}</small>
                  <button
                    role="switch"
                    aria-checked={item.enabled}
                    aria-label={"Enable " + tool.name}
                    disabled={save.isPending}
                    onClick={() =>
                      save.mutate(
                        items.map((row) =>
                          row === item
                            ? { ...item, enabled: !item.enabled }
                            : row,
                        ),
                      )
                    }
                  />
                </div>
              );
            })}
        </>
      )}
    </section>
  );
}
