// Which experiment the evaluation page shows (owner feedback, December 2026): the choice lives in the URL
// (?exp=…&tab=…&unit=…), so going to a run and back keeps the context, and without a choice the page
// opens the experiment that is running or was active last, not the first one alphabetically.
import type { EvalExperiment } from "@/lib/types";

export function defaultExperiment(list: EvalExperiment[]): string {
  if (!list.length) return "";
  const running = list.find((x) => x.status === "running");
  if (running) return running.id;
  const active = [...list]
    .filter((x) => x.heartbeat_at)
    .sort((a, b) => (b.heartbeat_at ?? "").localeCompare(a.heartbeat_at ?? ""));
  return (active[0] ?? list[list.length - 1]).id;
}

/** Link to a tab of an experiment, optionally focused on one unit. */
export function evalLink(experimentId: string, tab = "progress", unitId?: string): string {
  const q = new URLSearchParams({ exp: experimentId, tab });
  if (unitId) q.set("unit", unitId);
  return `/eval?${q.toString()}`;
}
