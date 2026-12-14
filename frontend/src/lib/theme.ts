// Colour theme (D-064): dark by default (the E5 study material shows the dark UI), light on request.
// The choice is stored per browser; "system" follows prefers-color-scheme.
import { useSyncExternalStore } from "react";

export type ThemeChoice = "dark" | "light" | "system";
const KEY = "mal-copilot-theme";
const listeners = new Set<() => void>();

export function storedTheme(): ThemeChoice {
  try {
    const v = localStorage.getItem(KEY);
    return v === "light" || v === "system" ? v : "dark";
  } catch {
    return "dark";
  }
}

export function resolvedTheme(choice: ThemeChoice = storedTheme()): "dark" | "light" {
  if (choice !== "system") return choice;
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

export function applyStoredTheme(): void {
  const root = document.documentElement;
  const theme = resolvedTheme();
  root.classList.toggle("light", theme === "light");
  root.classList.toggle("dark", theme === "dark");
}

export function setTheme(choice: ThemeChoice): void {
  try {
    localStorage.setItem(KEY, choice);
  } catch {
    /* ignore */
  }
  applyStoredTheme();
  listeners.forEach((l) => l());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  const media = window.matchMedia?.("(prefers-color-scheme: light)");
  const onMedia = () => {
    if (storedTheme() === "system") {
      applyStoredTheme();
      listener();
    }
  };
  media?.addEventListener?.("change", onMedia);
  return () => {
    listeners.delete(listener);
    media?.removeEventListener?.("change", onMedia);
  };
}

/** The stored choice and the theme in effect; re-renders when either changes. */
export function useTheme(): { choice: ThemeChoice; theme: "dark" | "light" } {
  const choice = useSyncExternalStore(subscribe, storedTheme, () => "dark" as ThemeChoice);
  return { choice, theme: resolvedTheme(choice) };
}
