import { useQuery } from "@tanstack/react-query";
import {
  ArrowUpRight,
  GitBranch,
  PanelRightClose,
  RotateCw,
} from "lucide-react";
import { memo, useEffect } from "react";
import { sshApi } from "./ssh-api";
import "./git-review.css";

type Changes = {
  branch: string;
  files: { path: string; status: string }[];
  staged: string;
  unstaged: string;
  truncated: boolean;
};

function ink(line: string, inHunk: boolean) {
  if (line.startsWith("diff --git ")) return "file";
  if (line.startsWith("@@")) return "range";
  if (!inHunk && /^(?:\+\+\+|---|index) /.test(line)) return "meta";
  if (line.startsWith("+")) return "add";
  if (line.startsWith("-")) return "remove";
  return "";
}

const Patch = memo(function Patch({
  title,
  source,
}: {
  title: string;
  source: string;
}) {
  if (!source) return null;
  const parts: { role: string; text: string }[] = [];
  let inHunk = false;
  for (const line of source.replace(/\n$/, "").split("\n")) {
    const role = ink(line, inHunk);
    if (role === "file") inHunk = false;
    if (role === "range") inHunk = true;
    if (role === "meta") continue;
    const value =
      role === "file" ? line.replace(/^diff --git a\/(.+) b\/\1$/, "$1") : line;
    const last = parts.at(-1);
    if (last?.role === role) last.text += "\n" + value;
    else parts.push({ role, text: value });
  }
  return (
    <section>
      <h3>{title}</h3>
      <pre>
        {parts.map(({ role, text }, i) => (
          <span key={i} data-diff={role}>
            {text}
            {"\n"}
          </span>
        ))}
      </pre>
    </section>
  );
});

export const GitReview = memo(function GitReview({
  thread,
  openFile,
  close,
}: {
  thread: string;
  openFile: (path: string) => void;
  close: () => void;
}) {
  const { data, error, refetch, isFetching } = useQuery({
    queryKey: ["git", thread],
    queryFn: ({ signal }) => sshApi.get<Changes>(thread + "/git", signal),
    gcTime: 0,
  });
  useEffect(() => {
    function dismiss(event: KeyboardEvent) {
      if (event.key === "Escape" && !document.querySelector("dialog[open]"))
        close();
    }
    window.addEventListener("keydown", dismiss);
    return () => window.removeEventListener("keydown", dismiss);
  }, [close]);
  return (
    <aside className="file-preview git-review" aria-label="Git changes">
      <div className="file-header">
        <GitBranch size={19} />
        <div className="file-title">
          <strong>Changes</strong>
          <span title={data?.branch}>{data?.branch || "Workspace"}</span>
        </div>
        <button
          type="button"
          aria-label="Refresh changes"
          title="Refresh changes"
          disabled={isFetching}
          onClick={() => void refetch()}
        >
          <RotateCw size={15} />
        </button>
        <button
          type="button"
          aria-label="Close changes"
          title="Close (Esc)"
          onClick={close}
        >
          <PanelRightClose size={17} />
        </button>
      </div>
      {error ? (
        <p role="alert" className="file-notice">
          {error.message}
        </p>
      ) : !data ? (
        <p className="file-notice" role="status">
          Checking for changes…
        </p>
      ) : (
        <div className="git-body" tabIndex={0}>
          {data.truncated && (
            <p className="file-notice">
              Large change set. Showing a partial review.
            </p>
          )}
          {data.files.length ? (
            <div className="changed-files">
              {data.files.map(({ path, status }) => (
                <button
                  type="button"
                  key={path}
                  title={path}
                  disabled={status.includes("D")}
                  onClick={() => openFile(path)}
                >
                  <code data-status={status.trim()[0]}>
                    {status === "??" ? "New" : status.trim()}
                  </code>
                  <span>{path}</span>
                  {!status.includes("D") && <ArrowUpRight size={13} />}
                </button>
              ))}
            </div>
          ) : (
            !data.truncated && (
              <p className="file-notice">No changes in this workspace.</p>
            )
          )}
          <Patch title="Staged" source={data.staged} />
          <Patch title="Unstaged" source={data.unstaged} />
        </div>
      )}
    </aside>
  );
});
