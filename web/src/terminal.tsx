import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import { Eraser, SquareTerminal } from "lucide-react";
import { threadPath } from "./ssh-api";
import "@xterm/xterm/css/xterm.css";
import "./terminal.css";

export default function TerminalPane({
  path,
  controls,
  visible = true,
}: {
  path: string;
  controls?: React.ReactNode;
  visible?: boolean;
}) {
  const container = useRef<HTMLDivElement>(null);
  const instance = useRef<Terminal | null>(null);
  const socket = useRef<WebSocket | null>(null);
  const [attempt, restart] = useState(0);
  const [status, setStatus] = useState("Connecting…");
  useEffect(() => {
    const element = container.current!;
    const previousFocus = document.activeElement;
    const terminal = new Terminal({
      fontFamily: '"IBM Plex Mono", monospace',
      fontSize: 13,
      lineHeight: 1.2,
      cursorBlink: true,
      scrollback: 6000,
      theme: {
        background: "#171b24",
        foreground: "#e7ecf6",
        cursor: "#c3d5ff",
        selectionBackground: "#49638b",
      },
    });
    instance.current = terminal;
    const fit = new FitAddon();
    terminal.loadAddon(fit);
    terminal.open(element);
    const url = new URL("/api/v1/" + path + "/terminal", location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const channel = new WebSocket(url);
    socket.current = channel;
    channel.binaryType = "arraybuffer";
    let ready = false;
    const resize = ({ cols, rows }: { cols: number; rows: number }) => {
      if (ready && channel.readyState === WebSocket.OPEN)
        channel.send(
          JSON.stringify({
            type: "resize",
            cols: Math.min(cols, 1000),
            rows: Math.min(rows, 1000),
          }),
        );
    };
    const send = (bytes: Uint8Array) => {
      if (!ready || channel.readyState !== WebSocket.OPEN) return;
      for (let i = 0; i < bytes.length; i += 65536)
        channel.send(bytes.slice(i, i + 65536));
    };
    const encoder = new TextEncoder();
    terminal.onData((text) => send(encoder.encode(text)));
    terminal.onBinary((text) =>
      send(Uint8Array.from(text, (c) => c.charCodeAt(0))),
    );
    terminal.onResize(resize);
    const observer = new ResizeObserver(() => {
      if (element.clientWidth && element.clientHeight) fit.fit();
    });
    observer.observe(element);
    channel.onmessage = ({ data }) => {
      if (typeof data === "string") {
        if (JSON.parse(data).type === "ready") {
          fit.fit();
          ready = true;
          resize(terminal);
          setStatus("");
          if (element.clientWidth && document.activeElement === previousFocus)
            terminal.focus();
        }
      } else terminal.write(new Uint8Array(data));
    };
    channel.onclose = (event) => {
      ready = false;
      setStatus(
        event.code === 1000
          ? "Shell closed"
          : "Terminal unavailable. Check the session and sign-in.",
      );
    };
    return () => {
      observer.disconnect();
      channel.onmessage = null;
      channel.onclose = null;
      channel.close();
      socket.current = null;
      terminal.dispose();
      instance.current = null;
    };
  }, [path, attempt]);
  useEffect(() => {
    if (visible && socket.current?.readyState === WebSocket.OPEN)
      instance.current?.focus();
  }, [visible]);
  return (
    <section className="jet-terminal" aria-label="Terminal">
      <div className="terminal-toolbar">
        <SquareTerminal size={16} /> <strong>Terminal</strong>
        <span role="status">{status}</span>
        {status && status !== "Connecting…" ? (
          <button
            onClick={() => {
              setStatus("Connecting…");
              restart((value) => value + 1);
            }}
          >
            New shell
          </button>
        ) : (
          <button
            aria-label="Clear terminal"
            title="Clear terminal"
            onClick={() => {
              instance.current?.clear();
              instance.current?.focus();
            }}
          >
            <Eraser size={15} />
          </button>
        )}
        {controls ??
          (!status && (
            <button onClick={() => socket.current?.close(1000)}>
              End shell
            </button>
          ))}
      </div>
      <div className="terminal-screen" ref={container} />
    </section>
  );
}

export function TerminalRoute() {
  const { targetId, nativeId } = useParams();
  return <TerminalPane path={threadPath(targetId!, nativeId!)} />;
}
