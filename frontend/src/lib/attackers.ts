// Attacker view of stage 3 (D-064): node states and moves on the instance graph at time t of one
// replayed iteration (GET /simulation/trace). Pure functions; visualisation only, no metrics.
import { splitInstanceStep } from "./elements";
import type { TraceResult } from "./types";

export type NodeState = "entry" | "reached" | "current" | "target" | "target-reached";
export interface NodeView {
  state: NodeState;
  note?: string;
  entry?: boolean;
  target?: boolean;
}

/** Value of the attacker filter that shows the engine's combined run. */
export const ALL_ATTACKERS = "__all__";
const assetOf = (step: string) => splitInstanceStep(step).asset;

/**
 * Node states, moves and counts at time t. The latest step of each attacker marks where it is now;
 * with all attackers selected every attacker is shown at its own latest step.
 */
export function attackerState(data: TraceResult, attacker: string, t: number) {
  const eps = 1e-9;
  const source = attacker === ALL_ATTACKERS ? data.combined : data.attackers.find((a) => a.name === attacker);
  const steps = (source?.steps ?? []).filter((s) => s.time <= t + eps);
  const entry = new Set((source?.entry_points ?? []).map(assetOf));
  const reached = new Map<string, Set<string>>();
  steps.forEach((s) => {
    const { asset, step } = splitInstanceStep(s.step);
    if (!reached.has(asset)) reached.set(asset, new Set());
    if (step) reached.get(asset)!.add(step);
  });
  // the latest step of each attacker marks where it is now; "All attackers" shows each attacker's own
  const people = attacker === ALL_ATTACKERS ? data.attackers : data.attackers.filter((a) => a.name === attacker);
  const here = new Map<string, string[]>();
  people.forEach((a) => {
    const own = a.steps.filter((s) => s.time <= t + eps);
    const last = own[own.length - 1];
    if (!last) return;
    const asset = assetOf(last.step);
    here.set(asset, [...(here.get(asset) ?? []), a.name]);
  });
  const targetAssets = new Set(data.targets.map(assetOf));
  const targetsReached = steps.filter((s) => data.targets.includes(s.step));
  const reachedTargetAssets = new Set(targetsReached.map((s) => assetOf(s.step)));

  const states: Record<string, NodeView> = {};
  const assets = new Set([...entry, ...reached.keys(), ...targetAssets, ...here.keys()]);
  assets.forEach((id) => {
    const n = reached.get(id)?.size ?? 0;
    const count = n ? `${n} step${n === 1 ? "" : "s"}` : undefined;
    if (here.has(id)) states[id] = { state: "current", note: here.get(id)!.join(", ") };
    else if (reachedTargetAssets.has(id)) states[id] = { state: "target-reached", note: count };
    else if (targetAssets.has(id)) states[id] = { state: "target", note: "target" };
    else if (n) states[id] = { state: "reached", note: count };
    else states[id] = { state: "entry", note: "entry" };
    states[id].entry = entry.has(id);
    states[id].target = targetAssets.has(id);
  });

  const seen = new Set<string>();
  const moves: [string, string][] = [];
  steps.forEach((s) => {
    if (!s.via) return;
    const from = assetOf(s.via);
    const to = assetOf(s.step);
    const key = `${from}>${to}`;
    if (from !== to && !seen.has(key)) {
      seen.add(key);
      moves.push([from, to]);
    }
  });

  return {
    states,
    moves,
    targetsReached,
    reachedSteps: steps.length,
    reachedAssets: reached.size,
    stepsOn: (asset: string) => reached.get(asset) ?? new Set<string>(),
  };
}
