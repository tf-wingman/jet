import { useMutation } from "@tanstack/react-query";
import { GitFork, MessageCircleQuestion, Minimize2, X } from "lucide-react";
import { useState, type KeyboardEvent } from "react";
import { commandKey } from "./coding-api";
import { Reply } from "./reply";
import { write, type ContextUsage, type RemoteThread } from "./ssh-api";
import "./thread-commands.css";

const commands = [
  {
    name: "btw",
    label: "Ask",
    hint: "Ask a side question outside the thread",
    icon: MessageCircleQuestion,
  },
  {
    name: "fork",
    label: "Fork",
    hint: "Continue in a separate thread",
    icon: GitFork,
  },
  {
    name: "compact",
    label: "Compact",
    hint: "Summarize earlier messages to free context",
    icon: Minimize2,
  },
] as const;
type Command = (typeof commands)[number];
type Result = { answer?: string; thread?: RemoteThread; message?: string };
type Request = { name: Command["name"]; text: string; key: string };

export function useThreadCommands({
  path,
  text,
  running,
  attached,
  change,
  complete,
  openFile,
}: {
  path: string;
  text: string;
  running: boolean;
  attached: boolean;
  change: (value: string) => void;
  complete: (thread?: RemoteThread) => void;
  openFile: (path: string) => void;
}) {
  const [highlight, setHighlight] = useState(0);
  const [hidden, setHidden] = useState(false);
  const request = useMutation({
    gcTime: 0,
    mutationFn: (input: Request) => write<Result>(path + "/commands", input),
  });
  const first = text.split(/\s/, 1)[0];
  const command = commands.find((item) => "/" + item.name === first);
  const extra = command ? text.slice(first.length).trim() : "";
  const options =
    !hidden && /^\/[a-z]*$/.test(text)
      ? commands.filter((item) => ("/" + item.name).startsWith(text))
      : [];
  const index = highlight < options.length ? highlight : 0;
  function validate() {
    if (!command) return;
    if (attached) return "Remove attachments before using a command.";
    if (command.name === "btw")
      return extra ? null : "Type a question after /btw.";
    if (extra) return "/" + command.name + " takes no arguments.";
    if (running && command.name === "compact")
      return "Wait until this turn finishes to compact.";
  }
  const issue = validate();

  function edit(value: string) {
    setHidden(false);
    setHighlight(0);
    change(value);
  }
  function pick(item: Command) {
    edit("/" + item.name + " ");
  }
  function run(input: Request) {
    request.mutate(input, { onSuccess: (result) => complete(result.thread) });
  }
  function keyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.nativeEvent.isComposing || event.shiftKey) return;
    if (options.length && !event.ctrlKey && !event.metaKey) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        setHighlight(
          (index + (event.key === "ArrowDown" ? 1 : -1) + options.length) %
            options.length,
        );
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        setHidden(true);
        return;
      }
      if (
        event.key === "Tab" ||
        (event.key === "Enter" && (!command || command.name === "btw"))
      ) {
        event.preventDefault();
        pick(options[index]);
        return;
      }
    }
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey || command)) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  }

  const isCommand = !!command || !!options.length || text === "/";
  const panel = options.length ? (
    <div
      className="command-panel command-options"
      role="listbox"
      aria-label="Thread commands"
      id="thread-commands"
    >
      {options.map(({ name, hint, icon: Icon }, n) => (
        <button
          id={"command-" + n}
          role="option"
          aria-selected={index === n}
          type="button"
          key={name}
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => pick(options[n])}
        >
          <Icon size={16} />
          <strong>/{name}</strong>
          <span>{hint}</span>
        </button>
      ))}
    </div>
  ) : request.variables && !request.data?.thread ? (
    <section
      className="command-panel command-result"
      aria-label="Command result"
      aria-live="polite"
    >
      <header>
        <strong>/{request.variables.name}</strong>
        <span>{request.variables.text || request.data?.message}</span>
        {!request.isPending && (
          <button
            className="quiet"
            type="button"
            aria-label="Dismiss result"
            onClick={() => request.reset()}
          >
            <X size={16} />
          </button>
        )}
      </header>
      {request.isPending && (
        <p role="status">
          {request.variables.name === "btw"
            ? "Asking on the side…"
            : "Working…"}
        </p>
      )}
      {request.error && (
        <p role="alert">
          {request.error.message}{" "}
          <button
            type="button"
            className="quiet"
            onClick={() => run(request.variables)}
          >
            Retry
          </button>
        </p>
      )}
      {request.data?.answer && (
        <Reply text={request.data.answer} openFile={openFile} />
      )}
    </section>
  ) : null;
  return {
    isCommand,
    label: command?.label,
    issue,
    panel,
    edit,
    keyDown,
    selected: options.length ? "command-" + index : undefined,
    canRun: !!command && !issue && !request.isPending,
    submit() {
      if (!command || issue || request.isPending) return;
      run({ name: command.name, text: extra, key: commandKey() });
      edit("");
    },
  };
}

export function ContextMeter({ usage }: { usage?: ContextUsage | null }) {
  if (!usage) return null;
  const { used, limit } = usage;
  const percent = limit ? Math.min(100, (used * 100) / limit) : null;
  const detail = limit
    ? used.toLocaleString() +
      " of " +
      limit.toLocaleString() +
      " context tokens used · " +
      Math.max(0, limit - used).toLocaleString() +
      " remaining"
    : used.toLocaleString() + " context tokens used";
  return (
    <span
      className="context-meter"
      role="img"
      aria-label={detail}
      title={detail}
      data-high={(percent ?? 0) >= 85}
    >
      {percent !== null ? (
        <>
          <svg
            width="16"
            height="16"
            viewBox="0 0 20 20"
            aria-hidden="true"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.6"
          >
            <circle cx="10" cy="10" r="7.2" opacity=".2" />
            <circle
              cx="10"
              cy="10"
              r="7.2"
              pathLength="100"
              transform="rotate(-90 10 10)"
              strokeDasharray={percent + " 100"}
              strokeLinecap="round"
            />
          </svg>
          {percent > 0 && percent < 1 ? "<1" : Math.round(percent)}%
        </>
      ) : (
        Intl.NumberFormat(undefined, { notation: "compact" }).format(used) +
        " tokens"
      )}
    </span>
  );
}
