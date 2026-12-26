import { useState } from "react";
import { Plus } from "lucide-react";
import { Dialog } from "@jet/ui";
import { sshApi } from "../ssh-api";
import { nameProblem } from "./types";

type Change = { name: string; remove?: boolean };

export function Credentials({
  base,
  names,
  refresh,
}: {
  base: string;
  names: string[];
  refresh: () => void;
}) {
  const [change, edit] = useState<Change>();
  const [error, report] = useState("");
  const [busy, setBusy] = useState(false);
  function close() {
    if (!busy) {
      edit(undefined);
      report("");
    }
  }
  async function submit(form: HTMLFormElement) {
    if (!change || busy) return;
    const data = new FormData(form);
    const name = change.name || String(data.get("name")).trim();
    const invalid = nameProblem(name, "Credential name");
    if (invalid) return report(invalid);
    if (!change.name && names.includes(name)) {
      report("Choose Replace to update an existing credential.");
      return;
    }
    setBusy(true);
    report("");
    try {
      // Keep the write-only value out of component state and query caches.
      await sshApi.request(
        base + "/credentials/" + encodeURIComponent(name),
        change.remove
          ? { method: "DELETE" }
          : {
              method: "PUT",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ value: data.get("value") }),
            },
      );
      form.reset();
      edit(undefined);
      refresh();
    } catch (e) {
      report((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="tool-toolbar">
        <h2>Credentials</h2>
        <button onClick={() => edit({ name: "" })}>
          <Plus size={15} /> Add credential
        </button>
      </div>
      {!names.length && (
        <p className="muted">No credentials on this profile.</p>
      )}
      {names.map((name) => (
        <div className="tool-row" key={name}>
          <span>{name}</span>
          <button onClick={() => edit({ name })}>Replace</button>
          <button
            className="tool-remove"
            onClick={() => edit({ name, remove: true })}
          >
            Delete
          </button>
        </div>
      ))}
      {change && (
        <Dialog
          close={close}
          title={
            change.remove
              ? "Delete " + change.name + "?"
              : change.name
                ? "Replace " + change.name
                : "Add credential"
          }
        >
          <form
            className="tool-editor"
            autoComplete="off"
            onSubmit={(event) => {
              event.preventDefault();
              void submit(event.currentTarget);
            }}
          >
            {change.remove ? (
              <p>Tools that use this credential will stop connecting.</p>
            ) : (
              <>
                {!change.name && (
                  <label>
                    Credential name
                    <input
                      name="name"
                      required
                      maxLength={48}
                      placeholder="docs-key"
                    />
                  </label>
                )}
                <label>
                  Secret value
                  <input
                    name="value"
                    type="password"
                    autoComplete="new-password"
                    required
                    maxLength={8192}
                  />
                </label>
                <small>
                  Stored in a private file on this session’s host. Jet only
                  displays its name.
                </small>
              </>
            )}
            {error && <p role="alert">{error}</p>}
            <div className="dialog-actions">
              <button type="button" onClick={close} disabled={busy}>
                Cancel
              </button>
              <button
                disabled={busy}
                className={change.remove ? "tool-remove" : "primary"}
              >
                {change.remove ? "Delete credential" : "Save credential"}
              </button>
            </div>
          </form>
        </Dialog>
      )}
    </>
  );
}
