import { useSyncExternalStore } from "react";

const key = "air-command-zoom";
let level = 100;
try {
  const saved = Number(localStorage.getItem(key));
  if (Number.isFinite(saved) && saved >= 50 && saved <= 200) level = saved;
} catch { /* Storage can be unavailable in private browsing. */ }
const listeners = new Set<() => void>();
function apply() {
  document.documentElement.style.zoom = String(level / 100);
  document.documentElement.style.setProperty("--app-zoom", String(level / 100));
}
function change(next: number) {
  level = Math.max(50, Math.min(200, next));
  apply();
  try { localStorage.setItem(key, String(level)); } catch { /* Keep session zoom. */ }
  listeners.forEach((notify) => notify());
}
apply();
// Capture shortcuts even while composing; leave all other keys to the editor.
window.addEventListener("keydown", (event) => {
  if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
  if (!["+", "=", "-", "0"].includes(event.key)) return;
  event.preventDefault();
  change(event.key === "0" ? 100 : level + (event.key === "-" ? -10 : 10));
}, { capture: true });

export function ZoomControls() {
  const value = useSyncExternalStore((notify) => {
    listeners.add(notify);
    return () => { listeners.delete(notify); };
  }, () => level);
  return <div role="group" aria-label="Zoom">
    <button type="button" aria-label="Zoom out" disabled={value <= 50} onClick={() => change(value - 10)}>−</button>
    <button type="button" aria-label="Reset zoom" onClick={() => change(100)}>{value}%</button>
    <button type="button" aria-label="Zoom in" disabled={value >= 200} onClick={() => change(value + 10)}>+</button>
  </div>;
}
