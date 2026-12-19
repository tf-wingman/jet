import { useState } from "react";

export const themes = [
  ["material-light", "Material Light"],
  ["material-dark", "Material Dark"],
  ["monokai-light", "Monokai Extended Light"],
  ["monokai-dark", "Monokai Extended Dark"],
  ["solarized-light", "Solarized Light"],
  ["solarized-dark", "Solarized Dark"],
];

export function ThemePicker() {
  const [theme, setTheme] = useState(
    document.documentElement.dataset.theme || "material-light",
  );
  return (
    <label>
      Theme
      <select
        value={theme}
        onChange={(event) => {
          setTheme(event.target.value);
          document.documentElement.dataset.theme = event.target.value;
          localStorage.setItem(
            "jet-coding-theme",
            event.target.value,
          );
        }}
      >
        {themes.map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
    </label>
  );
}

export function ErrorNotice({
  error,
  retry,
  observedAt,
}: {
  error: Error | null;
  retry: () => void;
  observedAt?: number;
}) {
  if (!error) return null;
  return (
    <div className="error-notice" role="alert">
      <span>
        {error.message}
        {!!observedAt &&
          ` · Last successful read ${new Date(observedAt).toLocaleTimeString()}`}
      </span>
      <button type="button" onClick={retry}>
        Retry
      </button>
    </div>
  );
}
