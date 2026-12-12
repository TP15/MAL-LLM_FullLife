// The current project (owner feedback, December 2026, D-053): chosen in the header and kept across pages and
// reloads. "" means all projects. The Runs page lists its runs, and the Evaluation page shows only the
// experiments whose runs go to it; new experiments put their runs there.
import { useSyncExternalStore } from "react";

const KEY = "malc.project";
const listeners = new Set<() => void>();

function read(): string {
  try {
    return window.localStorage.getItem(KEY) ?? "";
  } catch {
    return "";
  }
}

export function setCurrentProject(projectId: string): void {
  try {
    if (projectId) window.localStorage.setItem(KEY, projectId);
    else window.localStorage.removeItem(KEY);
  } catch {
    // storage unavailable (private mode): the choice lasts for this page only
  }
  listeners.forEach((l) => l());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

export function useCurrentProject(): string {
  return useSyncExternalStore(subscribe, read, () => "");
}
