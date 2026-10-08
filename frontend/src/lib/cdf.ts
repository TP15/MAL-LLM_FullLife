// Empirical CDF of the time to compromise per variant (UI spec §6.4). Iterations in which the
// target was not reached (null or beyond the horizon) count as "not compromised", so the curve ends
// at P(success) instead of 1.

import type { RawResults } from "./types";

export interface CdfPoint {
  t: number;
  [variant: string]: number;
}

export function cdf(raw: RawResults, target: string, horizon: number, steps = 60): CdfPoint[] {
  const variants = Object.keys(raw.variants);
  const sorted: Record<string, number[]> = {};
  for (const v of variants) {
    sorted[v] = raw.variants[v]
      .map((it) => it[target])
      .filter((t): t is number => t !== null && t !== undefined && t <= horizon)
      .sort((a, b) => a - b);
  }
  const points: CdfPoint[] = [];
  for (let i = 0; i <= steps; i++) {
    const t = (horizon * i) / steps;
    const point: CdfPoint = { t: Number(t.toFixed(4)) };
    for (const v of variants) {
      const n = raw.variants[v].length || 1;
      point[v] = countAtMost(sorted[v], t) / n;
    }
    points.push(point);
  }
  return points;
}

function countAtMost(sorted: number[], t: number): number {
  let lo = 0;
  let hi = sorted.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (sorted[mid] <= t) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}
