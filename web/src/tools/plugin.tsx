import { useState } from "react";
import type { Tool } from "./types";

const example = {
  kind: "plugin",
  version: 1,
  name: "review-kit",
  description: "Code review",
  contributes: [
    {
      kind: "skill",
      name: "review",
      description: "Review a change",
      body: "Review the diff and suggest tests.",
    },
  ],
};

export function readPlugin(data: FormData): Tool {
  let value;
  try {
    value = JSON.parse(String(data.get("manifest")));
  } catch {
    throw new Error("Enter a valid JSON manifest.");
  }
  if (
    value?.kind !== "plugin" ||
    value.version !== 1 ||
    !Array.isArray(value.contributes)
  )
    throw new Error("Use a version 1 Jet plugin with a contributes array.");
  return value;
}

export function PluginManifest({ tool }: { tool: Tool }) {
  const [text, setText] = useState(
    tool.kind === "plugin" ? JSON.stringify(tool, null, 2) : "",
  );
  const [error, setError] = useState("");
  return (
    <>
      <label>
        Load a manifest
        <input
          type="file"
          accept=".json,application/json"
          onChange={async (event) => {
            const file = event.target.files?.[0];
            if (!file) return;
            setError("");
            if (file.size > 4 * 1024 * 1024) {
              setError("Choose a manifest under 4 MB.");
              return;
            }
            try {
              setText(await file.text());
            } catch {
              setError("Could not read the manifest.");
            }
          }}
        />
      </label>
      {error && <span role="alert">{error}</span>}
      <label>
        Plugin manifest
        <textarea
          spellCheck={false}
          name="manifest"
          rows={11}
          required
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder={JSON.stringify(example, null, 2)}
        />
        <small>
          Review every command and browser lane before assigning this plugin.
          The whole bundle shares one switch and the sessions below.
        </small>
      </label>
      {!text && (
        <button
          type="button"
          onClick={() => setText(JSON.stringify(example, null, 2))}
        >
          Use example manifest
        </button>
      )}
    </>
  );
}
