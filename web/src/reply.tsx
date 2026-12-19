import { Check, CodeXml, Copy } from "lucide-react";
import { lazy, memo, Suspense, useEffect, useRef, useState } from "react";
import { fileLinks, localPath } from "./file-links";
import Markdown, { defaultUrlTransform, type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import "./reply.css";

const Syntax = lazy(() => import("./syntax"));

const CodeBlock = memo(function CodeBlock({
  language,
  source,
}: {
  language: string;
  source: string;
}) {
  const [status, setStatus] = useState("Copy");
  const timer = useRef<number>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  async function copy() {
    try {
      await navigator.clipboard.writeText(source);
      setStatus("Copied");
    } catch {
      setStatus("Select code to copy");
    }
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setStatus("Copy"), 2200);
  }

  return (
    <div className="reply-code">
      <div className="reply-code-bar">
        <CodeXml size={16} aria-hidden />
        <span>{language || "text"}</span>
        <button type="button" onClick={copy} aria-live="polite">
          {status === "Copied" ? <Check size={14} /> : <Copy size={14} />}
          {status}
        </button>
      </div>
      <pre tabIndex={0}>
        <code>
          {language ? (
            <Suspense fallback={source}>
              <Syntax language={language} source={source} />
            </Suspense>
          ) : (
            source
          )}
        </code>
      </pre>
    </div>
  );
});

const components: Components = {
  pre({ node, children }) {
    const code = node?.children[0];
    if (code?.type !== "element" || code.tagName !== "code")
      return <pre>{children}</pre>;
    const language =
      /language-([^\s,]+)/.exec(String(code.properties.className))?.[1] ?? "";
    const source = code.children
      .map((part) => (part.type === "text" ? part.value : ""))
      .join("");
    return <CodeBlock language={language} source={source} />;
  },
  table({ children }) {
    return (
      <div className="reply-table" tabIndex={0}>
        <table>{children}</table>
      </div>
    );
  },
};

export const Reply = memo(function Reply({
  text,
  paths,
  openFile,
  directory,
}: {
  text: string;
  paths?: string[];
  openFile: (path: string) => void;
  directory?: string;
}) {
  return (
    <div className="coding-markdown">
      <Markdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[[fileLinks, paths ?? []]]}
        urlTransform={(url, key) =>
          key === "href" && url.startsWith("file:///")
            ? url
            : defaultUrlTransform(url)
        }
        components={{
          ...components,
          img: ({ src, alt }) =>
            directory === undefined ? (
              <img src={src} alt={alt ?? ""} />
            ) : (
              <span>{alt}</span>
            ),
          a({ href, children }) {
            const path = localPath(href ?? "", directory ?? "");
            if (!path)
              return href && /^(https?:|mailto:)/i.test(href) ? (
                <a href={href} target="_blank" rel="noopener noreferrer">
                  {children}
                </a>
              ) : (
                <>{children}</>
              );
            return (
              <button
                type="button"
                className="file-link"
                title={`Open ${path}`}
                onClick={() => openFile(path)}
              >
                {children}
              </button>
            );
          },
        }}
      >
        {text}
      </Markdown>
    </div>
  );
});
