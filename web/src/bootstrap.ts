// Apply preferences before the UI mounts, including inside Jet's restricted WebKit panels.
const dark = matchMedia("(prefers-color-scheme: dark)").matches;
let theme = dark ? "material-dark" : "material-light";
try {
  // Copy existing preferences and drafts without replacing Jet state.
  for (const storage of [localStorage, sessionStorage]) {
    if (storage.getItem("jet-migrated-air-command") === "1") continue;
    for (const key of Object.keys(storage)) {
      if (
        !/^air-command-(coding-theme$|zoom$|inbox-thread$|ssh-(draft|send):|reading:)/.test(
          key,
        )
      )
        continue;
      const renamed = "jet-" + key.slice("air-command-".length);
      const value = storage.getItem(key);
      if (value !== null && storage.getItem(renamed) === null) {
        storage.setItem(renamed, value);
      }
    }
    storage.setItem("jet-migrated-air-command", "1");
  }
  const saved = localStorage.getItem("jet-coding-theme");
  if (saved && /^(material|monokai|solarized)-(light|dark)$/.test(saved))
    theme = saved;
} catch {
  // Use the system theme if this browser blocks storage.
}
document.documentElement.dataset.theme = theme;
