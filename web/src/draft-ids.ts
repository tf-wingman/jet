import { useSyncExternalStore } from "react";

export const draftChange = "air-command-draft-change";

function subscribe(change: () => void) {
  window.addEventListener(draftChange, change);
  window.addEventListener("storage", change);
  return () => {
    window.removeEventListener(draftChange, change);
    window.removeEventListener("storage", change);
  };
}

function draftSnapshot(endpoint: string) {
  const ids = new Set<string>();
  const prefix = `air-command-draft:${endpoint}/`;
  const pending = `air-command-pending:${endpoint}/`;
  for (let i = 0; i < sessionStorage.length; i++) {
    const key = sessionStorage.key(i);
    if (!key || (!key.startsWith(prefix) && !key.startsWith(pending))) continue;
    const id = key.startsWith(prefix)
      ? key.slice(prefix.length)
      : key.slice(pending.length);
    if (!/^[0-9a-f-]{36}$/i.test(id)) continue;
    try {
      const value = JSON.parse(sessionStorage.getItem(key) ?? "null");
      const draft = key.startsWith(prefix) ? value : value?.draft;
      if (draft?.text?.trim() || draft?.attachments?.length) ids.add(id);
    } catch {
      // A malformed local record should not affect other drafts.
    }
  }
  return [...ids].sort().join(",");
}

export function useDraftIds(endpoint: string) {
  const ids = useSyncExternalStore(subscribe, () => draftSnapshot(endpoint));
  return ids ? ids.split(",") : [];
}
