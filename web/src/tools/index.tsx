import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Blocks, BookOpen, Cable, Globe, Package, Search } from "lucide-react";
import { ErrorNotice } from "@jet/ui";
import { sshApi } from "../ssh-api";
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
  const cache = useQueryClient();
  const library = useQuery({
    queryKey: libraryKey,
    queryFn: ({ signal }) => sshApi.get<Library>("tools", signal),
  });
  const save = useMutation({
    mutationFn: async (items: Assignment[]) =>
      (
        await sshApi.request<Library>("tools", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...library.data, items }),
        })
      ).data,
    onSuccess: (value) => cache.setQueryData(libraryKey, value),
  });
  const items = library.data?.items ?? [];
  const shown = items.filter(({ tool }) =>
    (tool.name + " " + kinds[tool.kind])
      .toLowerCase()
      .includes(filter.trim().toLowerCase()),
  );
  return (
    <section className="jet-tools" aria-label="Jet tools">
      <header>
        <h1>Tools</h1>
      </header>
      <ErrorNotice error={library.error} retry={() => library.refetch()} />
      {save.error && (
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
            <h2>Library</h2>
            {!!items.length && (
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
          {!shown.length && (
            <p className="muted">
              {items.length
                ? "No matching tools."
                : "Your library is empty. Tools are only available to the sessions you choose."}
            </p>
          )}
          {shown.map((item) => {
            const { tool } = item;
            const Icon = icons[tool.kind];
            return (
              <div className="tool-row" key={tool.name}>
                <Icon size={19} />
                <span>
                  <strong>{tool.name}</strong>
                  <small>{kinds[tool.kind]}</small>
                </span>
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
