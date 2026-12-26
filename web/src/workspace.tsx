import { lazy, Suspense, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { PanelLeft } from "lucide-react";
import { ApiError, Dialog, ErrorNotice } from "@jet/ui";
import { Appearance, AppearanceSettings, useAppearance } from "./appearance";
import { SessionOverview, SessionRail } from "./sessions";
import { ConnectionSettings } from "./connection-settings";
import { previousThread } from "./inbox-selection";
import { type Target, sshApi, threadPath, threadUrl } from "./ssh-api";
import { AddSession, CreateRemoteThread } from "./ssh-connections";
import "./transcript.css";
import "./ssh-workspace.css";

const Conversation = lazy(() => import("./conversation"));
const Tools = lazy(() => import("./tools"));
const targetsKey = ["ssh", "targets"];

export function Workspace({ restoreSelection = false, tools = false }: { restoreSelection?: boolean; tools?: boolean }) {
  const { targetId, nativeId } = useParams();
  const navigate = useNavigate();
  const cache = useQueryClient();
  const [dialog, showDialog] = useState<"connection" | "new" | "preferences" | "session">();
  const [appearance, changeAppearance] = useAppearance();
  const preferences = () => showDialog("preferences");
  const [drawer, setDrawer] = useState(false);
  const [selected, setSelected] = useState("");
  const add = () => showDialog("connection");
  const manage = (id: string) => {
    setSelected(id);
    showDialog("session");
  };
  const create = (id?: string) => {
    setSelected(id ?? targetId ?? "");
    showDialog("new");
  };
  const targets = useQuery({
    queryKey: targetsKey,
    refetchInterval: 8000,
    refetchOnWindowFocus: true,
    queryFn: ({ signal }) => sshApi.get<{ items: Target[] }>("targets", signal),
  });
  const items = targets.data?.items ?? [];
  const current = items.find((item) => item.id === targetId);
  useEffect(() => {
    if (!restoreSelection || !targets.isFetched) return;
    const previous = previousThread();
    if (!previous) return;
    if (targets.data?.items.some((item) => item.id === previous.target))
      void navigate(threadUrl(previous.target, previous.thread), { replace: true });
  }, [restoreSelection, targets.isFetched, targets.data, navigate]);
  return (
    <Appearance.Provider value={appearance}>
    <div className="coding-app">
      <main className="coding-workspace ssh-workspace" data-instance-selected="true" data-drawer={drawer ? "open" : "closed"}>
        <div className="rail-container" onClick={(event) => {
          if ((event.target as HTMLElement).closest("a,button:not([aria-expanded],[aria-pressed])")) setDrawer(false);
        }}>
          <SessionRail targets={items} add={add} create={create} settings={preferences} />
        </div>
        {drawer && <button className="coding-drawer-scrim" aria-label="Close sidebar" onClick={() => setDrawer(false)}/>}
        <section className="coding-detail coding-thread" aria-label={tools ? "Tool settings" : "Conversation"}>
          <button className="quiet mobile-menu" aria-label="Open sidebar" onClick={() => setDrawer(true)}><PanelLeft size={18}/></button>
          <ErrorNotice error={targets.error} retry={() => targets.refetch()}/>
          {tools ? (
            <Suspense fallback={<p className="coding-note">Opening tools…</p>}>
              <Tools />
            </Suspense>
          ) : current && nativeId ? (
            <Suspense fallback={<p className="coding-note">Opening thread…</p>}>
              <Conversation key={threadPath(current.id, nativeId)} target={current} id={nativeId} preferences={preferences}/>
            </Suspense>
          ) : targets.isPending ? <p className="coding-note">Loading sessions…</p>
            : targets.error instanceof ApiError && targets.error.status === 401
              ? <p className="coding-note">Open the sign-in link from jet-service login-url.</p>
              : <>
                  {targetId && targets.data && <p className="coding-note">The selected session is unavailable.</p>}
                  <SessionOverview targets={items} add={add} create={create} manage={manage}/>
                </>}
        </section>
        {dialog === "connection" && (
          <AddSession
            close={() => showDialog(undefined)}
            saved={(target) => {
              cache.setQueryData<{items: Target[]}>(targetsKey, (old) => ({
                items: [target, ...(old?.items ?? []).filter(item => item.id !== target.id)],
              }));
              void cache.invalidateQueries({ queryKey: ["connection-settings"] });
              void cache.invalidateQueries({ queryKey: ["ssh", "directory", target.id] });
              void navigate("/connections");
              showDialog(undefined);
            }}
          />
        )}
        {dialog === "new" && (
          <CreateRemoteThread
            targets={items}
            selected={selected || undefined}
            add={() => showDialog("connection")}
            close={() => showDialog(undefined)}
            opened={(thread) => {
              void cache.invalidateQueries({
                queryKey: ["ssh", "directory", thread.target],
              });
              showDialog(undefined);
              void navigate(threadUrl(thread.target, thread.id));
            }}
          />
        )}
        {dialog === "preferences" && (
          <Dialog title="Preferences" close={() => showDialog(undefined)}>
            <AppearanceSettings change={changeAppearance} close={() => showDialog(undefined)} />
            <button onClick={() => manage(targetId || items[0]?.id || "")}>Manage sessions</button>
          </Dialog>
        )}
        {dialog === "session" && (
          <Dialog title="Session settings" close={() => showDialog(undefined)}>
            <ConnectionSettings initial={selected} close={() => showDialog(undefined)} saved={(id) => {
              void cache.invalidateQueries({ queryKey: targetsKey });
              void cache.invalidateQueries({ queryKey: ["ssh", "directory", id] });
            }} />
          </Dialog>
        )}
      </main>
    </div>
    </Appearance.Provider>
  );
}
