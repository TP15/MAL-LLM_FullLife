// Navigation of the evaluation section (D-075): a list of experiments at /eval, one page per experiment
// at /eval/<id> with the tabs run, results and judges (?tab=…&unit=…), and the form at /eval/new.
import type { EvalExperiment } from "@/lib/types";

export const EXPERIMENT_TABS = ["run", "results", "judges"] as const;
export type ExperimentTab = (typeof EXPERIMENT_TABS)[number];

/** Tabs of the former single page, mapped to the tab that holds their content now. */
const LEGACY_TABS: Record<string, ExperimentTab> = { experiments: "run", progress: "run", export: "run", results: "results", judges: "judges" };

/** A finished experiment opens on its results, every other one on the run tab. */
export function defaultTab(status: EvalExperiment["status"] | undefined): ExperimentTab {
  return status === "finished" ? "results" : "run";
}

export function asTab(value: string | null): ExperimentTab | null {
  if (!value) return null;
  return (EXPERIMENT_TABS as readonly string[]).includes(value) ? (value as ExperimentTab) : LEGACY_TABS[value] ?? null;
}

/** Link to a tab of an experiment, optionally focused on one unit. */
export function evalLink(experimentId: string, tab: ExperimentTab = "run", unitId?: string): string {
  const q = new URLSearchParams({ tab });
  if (unitId) q.set("unit", unitId);
  return `/eval/${encodeURIComponent(experimentId)}?${q.toString()}`;
}

/** The address an old link (/eval?exp=…&tab=…&unit=…) points to now, or null for the list itself. */
export function legacyEvalRedirect(params: URLSearchParams): string | null {
  const exp = params.get("exp");
  if (!exp) return null;
  return evalLink(exp, asTab(params.get("tab")) ?? "run", params.get("unit") ?? undefined);
}

const FINISHED = new Set(["done", "failed_validation", "error", "not_run_budget", "cancelled"]);

/**
 * Finished and total units of the last start (pilot units if the last start was a pilot). With the unit
 * list (status endpoint) the fixed stage-1 units are left out, as on the run tab; the list endpoint only
 * has the counts.
 */
export function unitProgress(exp: Pick<EvalExperiment, "units" | "pilot_units" | "last_start_pilot" | "unit_list">): { done: number; total: number } {
  const pilot = !!exp.last_start_pilot;
  if (exp.unit_list) {
    const relevant = exp.unit_list.filter((u) => u.pilot === pilot && !u.unit_id.startsWith("fixed:"));
    return { done: relevant.filter((u) => FINISHED.has(u.status)).length, total: relevant.length };
  }
  let done = 0;
  let total = 0;
  for (const [status, n] of Object.entries((pilot ? exp.pilot_units : exp.units) ?? {})) {
    total += n;
    if (FINISHED.has(status)) done += n;
  }
  return { done, total };
}

/** Status groups of the filter above the list of experiments. */
export const STATUS_FILTERS: Record<string, { label: string; match: (s: EvalExperiment["status"]) => boolean }> = {
  all: { label: "All", match: () => true },
  running: { label: "Running", match: (s) => s === "running" },
  attention: { label: "Paused", match: (s) => s === "paused" || s === "interrupted" },
  done: { label: "Done", match: (s) => s === "finished" },
  draft: { label: "Draft", match: (s) => s === "created" },
};
