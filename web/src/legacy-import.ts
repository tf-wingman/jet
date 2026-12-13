import type { Cluster } from "./wingman-integration";

const old = "wingman-coding-";
const themeKey = "air-command-coding-theme";
const scopes = ["draft", "pending", "control", "create", "formation"] as const;
const uuid = /^[0-9a-f-]{36}$/i;

export function hasLegacyState() {
  return [localStorage, sessionStorage].some((storage) =>
    Object.keys(storage).some((key) => key.startsWith(old)),
  );
}

export function matchingCluster(clusters: Cluster[]) {
  const endpoint = localStorage.getItem(old + "endpoint")?.replace(/\/$/, "");
  return endpoint
    ? clusters.find((cluster) => cluster.legacy_endpoints?.includes(endpoint))
    : clusters.length === 1
      ? clusters[0]
      : undefined;
}

export function importLegacyBrowser(cluster: Cluster) {
  let imported = 0;
  const base = new URL(
    `/api/v1/clusters/${encodeURIComponent(cluster.id)}/hangar`,
    window.location.origin,
  ).href;
  const save = (storage: Storage, key: string, value: string | null) => {
    if (value === null || storage.getItem(key) !== null) return;
    storage.setItem(key, value);
    imported++;
  };
  const theme = localStorage.getItem(old + "theme");
  if (theme && /^(material|monokai|solarized)-(light|dark)$/.test(theme)) {
    save(localStorage, themeKey, theme);
    document.documentElement.dataset.theme =
      localStorage.getItem(themeKey) ?? theme;
  }
  save(
    sessionStorage,
    "air-command-rail",
    sessionStorage.getItem(old + "rail"),
  );

  for (const key of Object.keys(sessionStorage)) {
    for (const scope of scopes) {
      const prefix = `${old}${scope}:`;
      for (const endpoint of cluster.legacy_endpoints ?? []) {
        const previous = prefix + endpoint;
        if (key === previous || key.startsWith(previous + "/")) {
          const remainder = key.slice(previous.length);
          save(
            sessionStorage,
            `air-command-${scope}:${base}${remainder}`,
            sessionStorage.getItem(key),
          );
        }
      }
    }
  }
  const last =
    cluster.deployment &&
    localStorage.getItem(old + "last:" + cluster.deployment);
  return {
    imported,
    previousThread: last && uuid.test(last) ? last : undefined,
  };
}
