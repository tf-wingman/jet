import type { Cluster } from "./wingman-integration";

const old = "wingman-coding-";
const themeKey = "jet-coding-theme";
const scopes = ["draft", "pending", "control", "create", "formation"] as const;
const uuid = /^[0-9a-f-]{36}$/i;
// Keep accepting browser exports saved before the product rename.
const format = "air-command-wingman-browser-v1";

type LegacyState = {
  format: typeof format;
  preferences: Record<string, string>;
  tab: Record<string, string>;
};

function legacyKey(key: string) {
  return ["endpoint", "theme", "rail"].some((suffix) => key === old + suffix) ||
    ["last", ...scopes].some((scope) => key.startsWith(`${old}${scope}:`));
}

function capturedState(): LegacyState {
  const capture = (storage: Storage) =>
    Object.fromEntries(
      Object.keys(storage).filter(legacyKey).map((key) => [key, storage.getItem(key) ?? ""]),
    );
  return { format, preferences: capture(localStorage), tab: capture(sessionStorage) };
}

export function downloadLegacyBrowserState() {
  const file = new Blob([JSON.stringify(capturedState(), null, 2)], { type: "application/json" });
  const link = document.createElement("a");
  const url = URL.createObjectURL(file);
  link.href = url;
  link.download = "wingman-coding-browser.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function readLegacyBrowserState(file: File): Promise<LegacyState> {
  if (file.size > 8_000_000) throw new Error("Choose a Wingman browser export smaller than 8 MB.");
  const state = JSON.parse(await file.text()) as LegacyState | null;
  const entriesAreValid = (data: unknown) =>
    !!data && typeof data === "object" && !Array.isArray(data) &&
    Object.entries(data).every(([key, value]) => legacyKey(key) && typeof value === "string");
  if (state?.format !== format || !entriesAreValid(state.preferences) || !entriesAreValid(state.tab))
    throw new Error("Choose a Wingman Coding browser export.");
  return state;
}

export function hasLegacyState() {
  return [localStorage, sessionStorage].some((storage) =>
    Object.keys(storage).some(legacyKey),
  );
}

export function matchingCluster(clusters: Cluster[], state?: LegacyState) {
  const value = state ? state.preferences[old + "endpoint"] : localStorage.getItem(old + "endpoint");
  const endpoint = value?.replace(/\/$/, "");
  return endpoint
    ? clusters.find((cluster) => cluster.legacy_endpoints?.includes(endpoint))
    : clusters.length === 1
      ? clusters[0]
      : undefined;
}

export function importLegacyBrowser(cluster: Cluster, state = capturedState()) {
  let imported = 0;
  let unmatched = 0;
  const base = new URL(
    `/api/v1/clusters/${encodeURIComponent(cluster.id)}/hangar`,
    window.location.origin,
  ).href;
  const save = (storage: Storage, key: string, value: string | undefined) => {
    if (value === undefined || storage.getItem(key) !== null) return;
    storage.setItem(key, value);
    imported++;
  };
  const theme = state.preferences[old + "theme"];
  if (theme && /^(material|monokai|solarized)-(light|dark)$/.test(theme)) {
    save(localStorage, themeKey, theme);
    document.documentElement.dataset.theme =
      localStorage.getItem(themeKey) ?? theme;
  }
  save(
    sessionStorage,
    "jet-rail",
    state.tab[old + "rail"] ?? state.preferences[old + "rail"],
  );

  for (const [key, value] of Object.entries({ ...state.preferences, ...state.tab })) {
    const scope = scopes.find((candidate) => key.startsWith(`${old}${candidate}:`));
    if (!scope) continue;
    const oldPath = key.slice(`${old}${scope}:`.length);
    const endpoint = cluster.legacy_endpoints?.find(
      (candidate) => oldPath === candidate || oldPath.startsWith(candidate + "/"),
    );
    if (endpoint) {
      save(sessionStorage, `jet-${scope}:${base}${oldPath.slice(endpoint.length)}`, value);
    } else unmatched++;
  }
  const last =
    cluster.deployment &&
    state.preferences[old + "last:" + cluster.deployment];
  return {
    imported,
    unmatched,
    previousThread: last && uuid.test(last) ? last : undefined,
  };
}
