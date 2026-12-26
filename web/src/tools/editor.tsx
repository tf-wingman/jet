import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Dialog, ErrorNotice } from "@jet/ui";
import { sessionName, sshApi, type Target } from "../ssh-api";
import { eligible, type Assignment } from "./types";

type Props = {
  item: Assignment;
  busy: boolean;
  error: Error | null;
  close: () => void;
  save: (value?: Assignment) => void;
};

export function Editor({ item, busy, error, close, save }: Props) {
  const [remove, confirm] = useState(false);
  const targets = useQuery({
    queryKey: ["ssh", "targets"],
    queryFn: ({ signal }) => sshApi.get<{ items: Target[] }>("targets", signal),
  });
  const sessions =
    targets.data?.items
      .filter(eligible)
      .filter(
        (target) =>
          item.tool.kind !== "provider" ||
          target.provider === item.tool.provider,
      ) ?? [];
  function submit(form: HTMLFormElement) {
    const data = new FormData(form);
    save({ ...item, sessions: data.getAll("session").map(String) });
  }
  return (
    <Dialog
      title={
        remove ? "Remove " + item.tool.name + "?" : "Edit " + item.tool.name
      }
      close={close}
    >
      {remove ? (
        <>
          <p>
            Remove this tool from Jet and all its assignments? Native provider
            settings will stay intact.
          </p>
          {error && <p role="alert">{error.message}</p>}
          <div className="dialog-actions">
            <button onClick={() => confirm(false)}>Back</button>
            <button
              className="tool-remove"
              disabled={busy}
              onClick={() => save()}
            >
              Confirm removal
            </button>
          </div>
        </>
      ) : (
        <form
          className="tool-editor"
          onSubmit={(event) => {
            event.preventDefault();
            submit(event.currentTarget);
          }}
        >
          <fieldset>
            <legend>Assigned sessions</legend>
            <ErrorNotice
              error={targets.error}
              retry={() => targets.refetch()}
            />
            {targets.isPending && <small>Loading sessions…</small>}
            {targets.data && !sessions.length && (
              <small>
                Add a local or SSH session to assign this tool. Paired sessions
                are managed on their host.
              </small>
            )}
            {sessions.map((target) => (
              <label key={target.id}>
                <input
                  type="checkbox"
                  name="session"
                  value={target.session_id}
                  defaultChecked={item.sessions.includes(target.session_id)}
                />
                {sessionName(target)}
              </label>
            ))}
          </fieldset>
          {error && <p role="alert">{error.message}</p>}
          <div className="dialog-actions">
            <button
              type="button"
              className="tool-remove"
              onClick={() => confirm(true)}
            >
              Remove
            </button>
            <button type="button" onClick={close}>
              Cancel
            </button>
            <button className="primary" disabled={busy || !targets.data}>
              Save tool
            </button>
          </div>
        </form>
      )}
    </Dialog>
  );
}
