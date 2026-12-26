import { lazy, Suspense, useEffect, useState, type RefObject } from "react";
import { ChevronDown, SquareTerminal, X } from "lucide-react";
import "./dock.css";

const TerminalPane = lazy(() => import("./terminal"));

export function usePaneSize(name: string, initial: number, horizontal = false) {
  const [size, setSize] = useState(initial);
  const adjust = (value: number) =>
    setSize(Math.min(75, Math.max(20, Math.round(value))));
  const handle = (
    <div
      className="pane-divider"
      role="separator"
      tabIndex={0}
      aria-label={"Resize " + name}
      aria-orientation={horizontal ? "vertical" : "horizontal"}
      aria-valuemin={20}
      aria-valuemax={75}
      aria-valuenow={size}
      onKeyDown={(event) => {
        const [more, less] = horizontal
          ? ["ArrowLeft", "ArrowRight"]
          : ["ArrowUp", "ArrowDown"];
        if (event.key === more || event.key === less) {
          event.preventDefault();
          adjust(size + (event.key === more ? 5 : -5));
        }
      }}
      onDoubleClick={() => adjust(initial)}
      onPointerDown={(event) =>
        event.currentTarget.setPointerCapture(event.pointerId)
      }
      onPointerMove={(event) => {
        if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
        const box =
          event.currentTarget.parentElement!.parentElement!.getBoundingClientRect();
        adjust(
          100 *
            (horizontal
              ? (box.right - event.clientX) / box.width
              : (box.bottom - event.clientY) / box.height),
        );
      }}
    />
  );
  return { size: size + "%", handle };
}

export function useTerminal(
  path: string,
  allowed: boolean,
  editor: RefObject<HTMLTextAreaElement | null>,
) {
  const [mode, setMode] = useState<"closed" | "hidden" | "open">("closed");
  const { size, handle } = usePaneSize("terminal", 35);
  const toggle = () =>
    setMode((value) => (value === "open" ? "hidden" : "open"));
  useEffect(() => {
    if (mode === "hidden") editor.current?.focus();
  }, [mode, editor]);
  useEffect(() => {
    if (!allowed) return;
    function shortcut(event: KeyboardEvent) {
      if (
        event.ctrlKey &&
        event.code === "Backquote" &&
        !document.querySelector("dialog[open]")
      ) {
        event.preventDefault();
        toggle();
      }
    }
    window.addEventListener("keydown", shortcut, true);
    return () => window.removeEventListener("keydown", shortcut, true);
  }, [allowed]);
  return {
    button: allowed && (
      <button
        type="button"
        title="Terminal (Ctrl + grave accent)"
        aria-label="Toggle terminal"
        aria-pressed={mode === "open"}
        onClick={toggle}
      >
        <SquareTerminal size={16} />
      </button>
    ),
    tray: allowed && mode !== "closed" && (
      <div
        hidden={mode === "hidden"}
        className="terminal-tray"
        style={{ flexBasis: size }}
      >
        {handle}
        <Suspense fallback={<p>Opening terminal…</p>}>
          <TerminalPane
            path={path}
            visible={mode === "open"}
            controls={
              <>
                <button
                  aria-label="Hide terminal"
                  title="Hide terminal"
                  onClick={toggle}
                >
                  <ChevronDown size={16} />
                </button>
                <button
                  aria-label="End shell"
                  title="End shell"
                  onClick={() => {
                    setMode("closed");
                    editor.current?.focus();
                  }}
                >
                  <X size={16} />
                </button>
              </>
            }
          />
        </Suspense>
      </div>
    ),
  };
}
