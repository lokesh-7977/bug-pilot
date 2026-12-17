import { useSyncExternalStore } from "react";

export const THEMES = ["system", "light", "dark"] as const;
export type Theme = (typeof THEMES)[number];
const KEY = "bugpilot-theme";
const CHANGED = "bugpilot-theme-changed";

/** Runs before the first paint, so a dark page never flashes white. Kept free of imports. */
export const themeScript = `(()=>{const d=matchMedia("(prefers-color-scheme: dark)");const a=()=>{let t=null;try{t=localStorage.getItem("${KEY}")}catch{}document.documentElement.dataset.theme=t==="dark"||(t!=="light"&&d.matches)?"dark":"light"};a();d.addEventListener("change",a);addEventListener("storage",a);addEventListener("${CHANGED}",a)})()`;

function read(): Theme {
  try {
    const stored = localStorage.getItem(KEY);
    return stored === "light" || stored === "dark" ? stored : "system";
  } catch {
    return "system";
  }
}

export function setTheme(theme: Theme) {
  if (theme === "system") localStorage.removeItem(KEY);
  else localStorage.setItem(KEY, theme);
  window.dispatchEvent(new Event(CHANGED));
}

function subscribe(listener: () => void) {
  window.addEventListener(CHANGED, listener);
  window.addEventListener("storage", listener);
  return () => {
    window.removeEventListener(CHANGED, listener);
    window.removeEventListener("storage", listener);
  };
}

export const useTheme = () =>
  useSyncExternalStore(subscribe, read, (): Theme => "system");
