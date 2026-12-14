// Experiment settings as a form (owner feedback, December 2026): the form state is turned into the same
// override object the API always took, so templates and the backend stay unchanged.
import type { EvalTemplate } from "@/lib/types";

export type FactorKey = "provider" | "model" | "pipeline" | "repair" | "retrieval" | "context_mode";

export interface ExperimentFormState {
  repetitions: number;
  cases: string[];
  factors: Record<FactorKey, string[]>;
  judges: string[];
}

export const FACTOR_KEYS: FactorKey[] = ["provider", "model", "pipeline", "repair", "retrieval", "context_mode"];
export const GENERATORS = ["main", "gemini", "anthropic", "openai", "fake"];
export const JUDGES = ["gemini", "anthropic", "openai"];
export const FAKE_JUDGES = ["fake-a", "fake-b", "fake-c"];

/** Levels offered per factor; levels a template uses are always offered too. */
export const FACTOR_OPTIONS: Record<FactorKey, string[]> = {
  provider: GENERATORS,
  model: ["main", "cheap"],
  pipeline: ["copilot", "baseline"],
  repair: ["default", "0", "1", "3", "3-patch", "3-full", "5-patch"],
  retrieval: ["default", "on", "off"],
  context_mode: ["full", "artifact_only", "no_decisions"],
};

/** Factors that only make sense for some kinds of generation. */
export function factorApplies(key: FactorKey, generation: string): boolean {
  if (generation !== "stage1" && generation !== "lifecycle") return false;
  if (key === "pipeline" || key === "retrieval") return generation === "stage1";
  if (key === "context_mode") return generation === "lifecycle";
  return true;
}

export function fromTemplate(tpl: EvalTemplate): ExperimentFormState {
  const factors = {} as Record<FactorKey, string[]>;
  for (const key of FACTOR_KEYS) factors[key] = [...(tpl.factors[key] ?? [])];
  return { repetitions: tpl.repetitions, cases: [...tpl.cases], factors, judges: [...tpl.judges] };
}

const same = (a: string[], b: string[]) => a.length === b.length && a.every((x, i) => x === b[i]);

/** Only what differs from the template; ``{}`` means "run the template as it is". */
export function buildOverrides(tpl: EvalTemplate, form: ExperimentFormState): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  if (form.repetitions !== tpl.repetitions) out.repetitions = form.repetitions;
  if (!same(form.cases, tpl.cases)) out.cases = form.cases;
  if (!same(form.judges, tpl.judges)) out.judges = form.judges;
  const factors: Record<string, string[]> = {};
  for (const key of FACTOR_KEYS) {
    if (!same(form.factors[key], tpl.factors[key] ?? [])) factors[key] = form.factors[key];
  }
  if (Object.keys(factors).length) out.factors = factors;
  return out;
}

/** Number of conditions (product of the factor levels) and units; mirrors ``plan_units`` for generation. */
export function plan(tpl: EvalTemplate, form: ExperimentFormState): { conditions: number; units: number } {
  if (tpl.generation !== "stage1" && tpl.generation !== "lifecycle") return { conditions: 1, units: 0 };
  const conditions = FACTOR_KEYS.reduce((n, key) => n * Math.max(1, form.factors[key].length), 1);
  return { conditions, units: conditions * form.cases.length * form.repetitions };
}

/** Problems that block "Create" (shown next to the button). */
export function problems(tpl: EvalTemplate, form: ExperimentFormState): string[] {
  const out: string[] = [];
  if (!Number.isInteger(form.repetitions) || form.repetitions < 1) out.push("At least one repetition.");
  if (tpl.cases.length && !form.cases.length) out.push("Select at least one case.");
  for (const key of FACTOR_KEYS) {
    if ((tpl.factors[key] ?? []).length && !form.factors[key].length) out.push(`Select at least one value for ${key}.`);
  }
  if (tpl.judges.length && !form.judges.length) out.push("Select at least one judge (the scorers of this template need one).");
  return out;
}

/** The offline variant: fake generator and fake judges, one repetition (no model calls, no cost). */
export function offline(form: ExperimentFormState, tpl: EvalTemplate): ExperimentFormState {
  return {
    ...form,
    repetitions: 1,
    factors: { ...form.factors, provider: ["fake"] },
    judges: tpl.judges.length ? [...FAKE_JUDGES] : [],
  };
}
