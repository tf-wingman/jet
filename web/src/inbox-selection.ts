const selectionKey = "air-command-inbox-thread";

type Selection = {
  kind: "ssh" | "cluster";
  target: string;
  thread: string;
};

export function rememberThread(kind: Selection["kind"], target: string, thread: string) {
  localStorage.setItem(selectionKey, JSON.stringify({ kind, target, thread }));
}

export function previousThread(): Selection | undefined {
  try {
    const stored = JSON.parse(localStorage.getItem(selectionKey) ?? "null") as Selection | null;
    if (
      stored &&
      (stored.kind === "ssh" || stored.kind === "cluster") &&
      typeof stored.target === "string" &&
      typeof stored.thread === "string"
    ) return stored;
  } catch {
    localStorage.removeItem(selectionKey);
  }
}
