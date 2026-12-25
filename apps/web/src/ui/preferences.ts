import {useCallback, useEffect, useState} from "react";

// Appearance preferences: stored per browser, kept on sign-out (they are not account data).
export type Theme = "system" | "dark" | "light";
export type Density = "comfortable" | "compact";
/** PB-1502: "system" follows prefers-reduced-motion; "off" stops every animation and transition. */
export type Motion = "system" | "on" | "off";
const THEME_KEY = "pref:theme";
const DENSITY_KEY = "pref:density";
const MOTION_KEY = "pref:motion";

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}
function write(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* storage blocked */
  }
}

export const storedTheme = (): Theme => {
  const v = read(THEME_KEY);
  return v === "dark" || v === "light" ? v : "system";
};
export const storedDensity = (): Density => (read(DENSITY_KEY) === "compact" ? "compact" : "comfortable");
export const storedMotion = (): Motion => {
  const v = read(MOTION_KEY);
  return v === "on" || v === "off" ? v : "system";
};

/**
 * Sets data-theme / data-density / data-motion on <html>; "system" leaves the theme to prefers-color-scheme and
 * motion to prefers-reduced-motion.
 */
export function applyPreferences(
  theme: Theme = storedTheme(),
  density: Density = storedDensity(),
  root: HTMLElement = document.documentElement,
  motion: Motion = storedMotion(),
) {
  if (theme === "system") root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", theme);
  if (density === "compact") root.setAttribute("data-density", "compact");
  else root.removeAttribute("data-density");
  if (motion === "system") root.removeAttribute("data-motion");
  else root.setAttribute("data-motion", motion);
  // The browser's own bars take the page colour, also when the theme differs from the system's.
  document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]').forEach(meta => {
    const own = meta.media.includes("dark") ? "dark" : "light";
    meta.content = BAR[theme === "system" ? own : theme];
  });
}

const BAR = {light: "#12251e", dark: "#0c1411"};

/** What is on screen now: the chosen theme, or the system's. */
export const effectiveTheme = (theme: Theme): "dark" | "light" =>
  theme !== "system" ? theme : window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark";

const CHANGED = "pb:preferences";
const changed = () => window.dispatchEvent(new Event(CHANGED));

export function usePreferences() {
  const [theme, setThemeState] = useState<Theme>(storedTheme);
  const [density, setDensityState] = useState<Density>(storedDensity);
  const [motion, setMotionState] = useState<Motion>(storedMotion);
  // Several places show the same choice (the menu, the settings page); they follow each other.
  useEffect(() => {
    const sync = () => {
      setThemeState(storedTheme());
      setDensityState(storedDensity());
      setMotionState(storedMotion());
    };
    window.addEventListener(CHANGED, sync);
    return () => window.removeEventListener(CHANGED, sync);
  }, []);
  const setTheme = useCallback((next: Theme) => {
    write(THEME_KEY, next);
    setThemeState(next);
    applyPreferences(next);
    changed();
  }, []);
  const setDensity = useCallback((next: Density) => {
    write(DENSITY_KEY, next);
    setDensityState(next);
    applyPreferences(undefined, next);
    changed();
  }, []);
  const setMotion = useCallback((next: Motion) => {
    write(MOTION_KEY, next);
    setMotionState(next);
    applyPreferences(undefined, undefined, undefined, next);
    changed();
  }, []);
  return {theme, density, motion, setTheme, setDensity, setMotion};
}
