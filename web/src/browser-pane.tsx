import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  ExternalLink,
  Globe,
  RotateCw,
  X,
} from "lucide-react";
import { usePaneSize } from "./dock";
import "./browser-pane.css";

function address(text: string) {
  const local = /^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(\/|$)/i.test(text);
  const url = new URL(
    local
      ? "http://" + text
      : /^[a-z][\w+.-]*:/i.test(text)
        ? text
        : "https://" + text,
  );
  if (
    !["http:", "https:"].includes(url.protocol) ||
    url.username ||
    url.password ||
    url.origin === location.origin
  )
    throw new Error("Enter an HTTP or HTTPS address outside Jet.");
  return url.href;
}

export function BrowserPane({
  hidden,
  close,
}: {
  hidden: boolean;
  close: () => void;
}) {
  const [history, setHistory] = useState<string[]>([]);
  const [index, setIndex] = useState(-1);
  const [text, setText] = useState("");
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!hidden) field.current?.focus();
  }, [hidden]);
  const [issue, report] = useState("");
  const [version, reload] = useState(0);
  const { size, handle } = usePaneSize("browser", 48, true);
  const current = history[index];
  const supported = "credentialless" in HTMLIFrameElement.prototype;
  function go(position: number) {
    setIndex(position);
    setText(history[position]);
    report("");
  }
  function open() {
    try {
      const url = address(text.trim());
      const next = [...history.slice(0, index + 1), url].slice(-60);
      setHistory(next);
      setIndex(next.length - 1);
      setText(url);
      report("");
      reload((value) => value + 1);
    } catch {
      report("Enter an HTTP or HTTPS address outside Jet.");
    }
  }
  return (
    <aside
      className="file-preview browser-preview"
      aria-label="Browser preview"
      hidden={hidden}
      style={{ flexBasis: "clamp(320px, " + size + ", 100% - 320px)" }}
    >
      {handle}
      <div className="browser-content">
        <div className="browser-bar">
          <button
            disabled={index <= 0}
            aria-label="Previous address"
            onClick={() => go(index - 1)}
          >
            <ArrowLeft size={15} />
          </button>
          <button
            disabled={index >= history.length - 1}
            aria-label="Next address"
            onClick={() => go(index + 1)}
          >
            <ArrowRight size={15} />
          </button>
          <button
            disabled={!current}
            aria-label="Reload preview"
            onClick={() => reload((value) => value + 1)}
          >
            <RotateCw size={14} />
          </button>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              open();
            }}
          >
            <input
              ref={field}
              value={text}
              aria-label="Web address"
              autoComplete="off"
              spellCheck={false}
              placeholder="Enter a web address"
              required
              onFocus={(event) => event.currentTarget.select()}
              onChange={(event) => setText(event.target.value)}
            />
          </form>
          {current && (
            <a
              href={current}
              target="_blank"
              rel="noopener noreferrer"
              title="Open entered address externally"
              aria-label="Open address externally"
            >
              <ExternalLink size={15} />
            </a>
          )}
          <button
            onClick={close}
            title="Close browser"
            aria-label="Close browser"
          >
            <X size={16} />
          </button>
        </div>
        {issue && <p role="alert">{issue}</p>}
        {current && supported ? (
          <>
            <iframe
              key={index + "-" + version}
              title="Web preview"
              sandbox="allow-scripts allow-forms"
              referrerPolicy="no-referrer"
              {...{ credentialless: "" }}
              src={current}
            />
            <small>
              Site blocking previews? Open the entered address externally.
            </small>
          </>
        ) : (
          <div className="browser-empty">
            <Globe size={26} />
            <strong>
              {supported ? "Preview a website" : "Open pages externally"}
            </strong>
            <span>
              {supported
                ? "Enter an address above to preview a site without sharing your browser session."
                : "This browser does not support isolated previews. Use the external link or Jet desktop."}
            </span>
          </div>
        )}
      </div>
    </aside>
  );
}
