import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { type Api } from "@jet/ui";
import type { Attachment } from "./models";

export function commandKey() {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (value) =>
    value.toString(16).padStart(2, "0"),
  ).join("");
  return [
    hex.slice(0, 8),
    hex.slice(8, 12),
    hex.slice(12, 16),
    hex.slice(16, 20),
    hex.slice(20),
  ].join("-");
}

export function useStoredSubmission<T>(name: string) {
  const [value, setValue] = useState<T | null>(() => {
    try {
      const item = sessionStorage.getItem(name);
      return item ? JSON.parse(item) : null;
    } catch {
      return null;
    }
  });
  const latest = useRef(value);
  function save(update: T | null | ((previous: T | null) => T | null)) {
    const next =
      typeof update === "function"
        ? (update as (previous: T | null) => T | null)(latest.current)
        : update;
    latest.current = next;
    setValue(next);
    try {
      if (next) sessionStorage.setItem(name, JSON.stringify(next));
      else sessionStorage.removeItem(name);
    } catch {
      // The current view can still retry a submission held in memory.
    }
  }
  return [value, save] as const;
}

export function useAttachmentUpload(
  api: Api,
  added: (file: Attachment) => void,
) {
  return useMutation({
    mutationFn: (file: File) => upload(api, file),
    onSuccess: added,
  });
}

async function upload(api: Api, file: File): Promise<Attachment> {
  if (!globalThis.crypto?.subtle)
    throw new Error("File hashing requires a secure browser context.");
  const sha = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  const hash = Array.from(new Uint8Array(sha), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
  await api.request(`files/${hash}/content`, {
    method: "PUT",
    headers: { "Content-Type": "application/octet-stream" },
    body: file,
  });
  return { hash, filename: file.name };
}
