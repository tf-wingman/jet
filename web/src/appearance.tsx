import { ThemePicker } from "@jet/ui";
import { Check, Minus, Plus, X } from "lucide-react";
import { createContext, useContext, useEffect, useState } from "react";
import { scenes, StatusArt } from "./status-art";
import { ZoomControls } from "./zoom";
import "./appearance.css";

type Settings = { scene: string; motion: boolean; font: number };
const defaults: Settings = { scene: "comet", motion: true, font: 15 };
const key = "jet-appearance";

function load(): Settings {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? "{}");
    return {
      scene:
        saved.scene === "plain" || scenes.some((s) => s.id === saved.scene)
          ? saved.scene
          : defaults.scene,
      motion: saved.motion !== false,
      font:
        Number.isInteger(saved.font) && saved.font >= 11 && saved.font <= 24
          ? saved.font
          : defaults.font,
    };
  } catch {
    return defaults;
  }
}

export const Appearance = createContext(defaults);

export function useAppearance() {
  const [settings, change] = useState(load);
  useEffect(() => {
    document.documentElement.style.setProperty(
      "--reading-size",
      settings.font + "px",
    );
    document.documentElement.dataset.motion = settings.motion ? "on" : "off";
    try {
      localStorage.setItem(key, JSON.stringify(settings));
    } catch {
      /* Session only. */
    }
  }, [settings]);
  return [settings, change] as const;
}

function Clock({ start }: { start?: number }) {
  const [opened] = useState(Date.now);
  const [now, tick] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => tick(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const seconds = Math.max(0, Math.floor((now - (start ?? opened)) / 1000));
  return (
    <time aria-label="Elapsed time" dateTime={"PT" + seconds + "S"}>
      {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}
    </time>
  );
}

export function WorkingLine({
  label = "Working",
  start,
  paused,
  preferences,
  sample,
}: {
  label?: string;
  start?: number;
  paused?: boolean;
  preferences?: () => void;
  sample?: boolean;
}) {
  const { scene, motion } = useContext(Appearance);
  const content = (
    <>
      <span className="turn-state" role={sample ? undefined : "status"}>
        <span className="turn-light" aria-hidden />
        {label}
      </span>
      {sample ? <time>0:12</time> : <Clock start={start} />}
      <StatusArt id={scene} motion={motion && !paused} />
    </>
  );
  return sample ? (
    <div className="turn-line">{content}</div>
  ) : (
    <button
      type="button"
      className="turn-line"
      data-paused={paused}
      onClick={preferences}
      title="Customize status line"
    >
      {content}
    </button>
  );
}

export function AppearanceSettings({
  change,
  close,
}: {
  change: (settings: Settings) => void;
  close: () => void;
}) {
  const settings = useContext(Appearance);
  const { font, motion, scene } = settings;
  return (
    <section className="appearance" aria-label="Appearance">
      <button
        type="button"
        className="appearance-close"
        aria-label="Close preferences"
        onClick={close}
      >
        <X size={17} />
      </button>
      <h3>Appearance</h3>
      <ThemePicker />
      <div className="setting-row">
        Text size
        <div role="group" aria-label="Text size">
          <button
            type="button"
            disabled={font <= 11}
            aria-label="Decrease text size"
            onClick={() => change({ ...settings, font: font - 1 })}
          >
            <Minus size={14} />
          </button>
          <button
            type="button"
            aria-label="Reset text size"
            onClick={() => change({ ...settings, font: defaults.font })}
          >
            {font} px
          </button>
          <button
            type="button"
            disabled={font >= 24}
            aria-label="Increase text size"
            onClick={() => change({ ...settings, font: font + 1 })}
          >
            <Plus size={14} />
          </button>
        </div>
      </div>
      <div className="setting-row">
        Interface zoom
        <ZoomControls />
      </div>
      <h3>Status line</h3>
      <div className="turn-sample">
        <WorkingLine sample />
      </div>
      <label>
        Status theme
        <select
          value={scene}
          onChange={(event) =>
            change({ ...settings, scene: event.target.value })
          }
        >
          {scenes.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
          <option value="plain">Text only</option>
        </select>
      </label>
      <label className="motion-switch">
        Animations
        <input
          type="checkbox"
          role="switch"
          checked={motion}
          onChange={(event) =>
            change({ ...settings, motion: event.target.checked })
          }
        />
        <span aria-hidden>{motion && <Check size={12} />}</span>
      </label>
    </section>
  );
}
