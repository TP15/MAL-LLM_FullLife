// Which provider/model produced an artifact version (UI spec §5: shown on every version).
// The LCO records provider and model per LLM call in the token ledger; an artifact version is
// attributed to the latest producing call of its stage before the version was stored.

import type { LCO, StageArtifact, TokenLedgerEntry } from "./types";

/** Ledger purposes that do not produce the stage's artifact (auxiliary calls). */
const AUXILIARY = new Set(["rationale", "digest", "glossary", "inventory", "key_check"]);
const DETERMINISTIC = new Set(["sim_results", "metrics"]);

export interface Attribution {
  label: string; // e.g. "anthropic · claude-opus-5-5"
  purpose: string | null; // generation, retry, refine, report, ...
  attempt: number | null;
}

export function attributeArtifact(lco: Pick<LCO, "token_ledger">, artifact: StageArtifact): Attribution {
  if (DETERMINISTIC.has(artifact.kind)) return { label: "simulation engine (deterministic)", purpose: null, attempt: null };
  if (artifact.created_by === "human") return { label: "human edit", purpose: "edit", attempt: null };
  const created = Date.parse(artifact.created_at);
  let best: TokenLedgerEntry | null = null;
  for (const entry of lco.token_ledger) {
    if (entry.stage !== artifact.stage || AUXILIARY.has(entry.purpose)) continue;
    const t = Date.parse(entry.timestamp);
    if (t <= created && (best === null || t >= Date.parse(best.timestamp))) best = entry;
  }
  if (best === null) return { label: "unknown model", purpose: null, attempt: null };
  return { label: `${best.provider} · ${best.model}`, purpose: best.purpose, attempt: best.attempt };
}

/** Distinct provider/model pairs used in a run (a notice is shown when it is more than one). */
export function modelsUsed(lco: Pick<LCO, "token_ledger">): string[] {
  return [...new Set(lco.token_ledger.map((e) => `${e.provider} · ${e.model}`))];
}
