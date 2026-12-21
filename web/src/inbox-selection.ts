const selectionKey = "jet-inbox-thread";

type Selection = {
  kind: "ssh";
  target: string;
  thread: string;
};

export function rememberThread(target: string, thread: string) {
  localStorage.setItem(selectionKey, JSON.stringify({ kind: "ssh", target, thread }));
}

export function forgetThread(target: string, thread: string) {
  const saved = previousThread();
  if (saved?.target === target && saved.thread === thread)
    localStorage.removeItem(selectionKey);
}

export function previousThread(): Selection | undefined {
  try {
    const stored = JSON.parse(localStorage.getItem(selectionKey) ?? "null") as Selection | null;
    if (
      stored &&
      stored.kind === "ssh" &&
      typeof stored.target === "string" &&
      typeof stored.thread === "string"
    ) return stored;
  } catch {
    localStorage.removeItem(selectionKey);
  }
}
