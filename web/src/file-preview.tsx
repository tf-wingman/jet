import { useQuery } from "@tanstack/react-query";
import {
  Check,
  CodeXml,
  Copy,
  Eye,
  FileCode2,
  FileText,
  PanelRightClose,
  RotateCw,
} from "lucide-react";
import { memo, useEffect, useState } from "react";
import { sshApi } from "./ssh-api";
import { Reply } from "./reply";
import "./file-preview.css";

type FileData = {
  path: string;
  kind: "markdown" | "html" | "code";
  language: string;
  tokens: [string | null, string][];
  html?: string;
};

export const FilePreview = memo(function FilePreview({
  thread,
  path,
  openFile,
  collapse,
  collapsed,
}: {
  thread: string;
  path: string;
  openFile: (path: string) => void;
  collapse: () => void;
  collapsed: boolean;
}) {
  const { data, error, refetch, isFetching } = useQuery({
    queryKey: ["file", thread, path],
    queryFn: ({ signal }) =>
      sshApi.get<FileData>(
        thread + "/preview?" + new URLSearchParams({ path }),
        signal,
      ),
    gcTime: 0,
  });
  const [sourceMode, setSourceMode] = useState(false);
  const [copyStatus, setCopyStatus] = useState("");
  useEffect(() => {
    if (!copyStatus) return;
    const timer = window.setTimeout(() => setCopyStatus(""), 1800);
    return () => window.clearTimeout(timer);
  }, [copyStatus]);
  useEffect(() => {
    if (collapsed) return;
    function dismiss(event: KeyboardEvent) {
      if (event.key === "Escape" && !document.querySelector("dialog[open]"))
        collapse();
    }
    window.addEventListener("keydown", dismiss);
    return () => window.removeEventListener("keydown", dismiss);
  }, [collapsed, collapse]);

  const filename = data?.path ?? path;
  const directory = filename
    .slice(0, filename.lastIndexOf("/") + 1)
    .replace(/\/$/, "");
  const source = data?.tokens.map(([, value]) => value).join("") ?? "";
  const count = source ? source.replace(/\n$/, "").split("\n").length : 0;
  const rendered = data?.kind !== "code" && !sourceMode;
  const Icon = data?.kind === "markdown" ? FileText : FileCode2;
  return (
    <aside
      className="file-preview"
      aria-label="File preview"
      hidden={collapsed}
    >
      <div className="file-header">
        <Icon size={20} />
        <div className="file-title" title={filename}>
          <strong>{filename.split("/").at(-1)}</strong>
          <span>{directory || "Workspace"}</span>
        </div>
        <button
          type="button"
          aria-label="Reload file"
          title="Reload file"
          disabled={isFetching}
          onClick={() => void refetch()}
        >
          <RotateCw size={15} />
        </button>
        <button
          type="button"
          aria-label="Collapse file preview"
          title="Collapse (Esc)"
          onClick={collapse}
        >
          <PanelRightClose size={17} />
        </button>
      </div>
      {error ? (
        <p className="file-notice" role="alert">
          {error.message}
        </p>
      ) : !data ? (
        <p className="file-notice" role="status">
          Opening file…
        </p>
      ) : (
        <>
          <div className="file-toolbar">
            {data.kind !== "code" && (
              <div className="file-tabs">
                <button
                  type="button"
                  aria-pressed={rendered}
                  onClick={() => setSourceMode(false)}
                >
                  <Eye size={14} />
                  Preview
                </button>
                <button
                  type="button"
                  aria-pressed={!rendered}
                  onClick={() => setSourceMode(true)}
                >
                  <CodeXml size={14} />
                  Source
                </button>
              </div>
            )}
            <span>{data.language}</span>
            <span>
              {count} {count === 1 ? "line" : "lines"}
            </span>
            <button
              type="button"
              aria-label={copyStatus || "Copy source"}
              title="Copy source"
              disabled={!navigator.clipboard}
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(source);
                  setCopyStatus("Copied");
                } catch {
                  setCopyStatus("Copy failed");
                }
              }}
            >
              {copyStatus === "Copied" ? (
                <Check size={15} />
              ) : (
                copyStatus || <Copy size={15} />
              )}
            </button>
          </div>
          {rendered && data.kind === "html" ? (
            <iframe
              title="Rendered HTML"
              sandbox=""
              referrerPolicy="no-referrer"
              srcDoc={data.html}
            />
          ) : rendered ? (
            <div className="file-document" tabIndex={0}>
              <Reply text={source} directory={directory} openFile={openFile} />
            </div>
          ) : (
            <div className="file-source coding-markdown" tabIndex={0}>
              <pre aria-hidden="true">
                {Array.from({ length: count }, (_, i) => i + 1).join("\n")}
              </pre>
              <pre>
                <code>
                  {data.tokens.map(([role, text], index) =>
                    role ? (
                      <span
                        key={index}
                        style={{ color: "var(--md-" + role + ")" }}
                      >
                        {text}
                      </span>
                    ) : (
                      text
                    ),
                  )}
                </code>
              </pre>
            </div>
          )}
        </>
      )}
    </aside>
  );
});
