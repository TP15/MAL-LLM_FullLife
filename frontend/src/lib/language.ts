// Helpers on the stage-1 language JSON (MALModel, src/mal_copilot/stages/stage1_dsl/mal_schema.py).
// Association syntax: Left [leftField] <-- Name --> [rightField] Right. The field written next to an
// asset is that asset's own role, so an instance link "source --field--> target" uses the field that
// is written next to the *target* type: field == rightField when the source is on the left side.

export interface MalAssociation {
  name: string;
  description?: string;
  left_asset: string;
  left_field: string;
  left_multiplicity?: string;
  right_asset: string;
  right_field: string;
  right_multiplicity?: string;
}
export interface MalStep {
  name: string;
  step_type: "or" | "and" | "defense";
  description?: string;
  ttc?: { distribution: string; parameters: number[] } | null;
  reaches?: string[];
  append_reaches?: boolean;
}
export interface MalAsset {
  name: string;
  description?: string;
  is_abstract: boolean;
  extends: string | null;
  attack_steps?: MalStep[];
}
export interface MalModel {
  language_id: string;
  version: string;
  categories: { name: string; description?: string; assets: MalAsset[] }[];
  associations: MalAssociation[];
}

export function parseLanguage(text: string | undefined): MalModel | null {
  if (!text) return null;
  try {
    return JSON.parse(text) as MalModel;
  } catch {
    return null;
  }
}

/** Ancestors of a type including itself (``extends`` chain). */
export function lineage(model: MalModel, type: string): string[] {
  const parent = new Map(model.categories.flatMap((c) => c.assets.map((a) => [a.name, a.extends] as const)));
  const chain = [type];
  for (let t = parent.get(type); t && !chain.includes(t); t = parent.get(t)) chain.push(t);
  return chain;
}

/** Name of the association behind ``source --field--> target`` (null if unknown). */
export function associationName(model: MalModel | null, sourceType: string, field: string): string | null {
  if (!model) return null;
  const types = lineage(model, sourceType);
  const hit =
    model.associations.find((a) => a.right_field === field && types.includes(a.left_asset)) ??
    model.associations.find((a) => a.left_field === field && types.includes(a.right_asset)) ??
    model.associations.find((a) => a.right_field === field || a.left_field === field);
  return hit?.name ?? null;
}

export function assets(model: MalModel): MalAsset[] {
  return model.categories.flatMap((c) => c.assets);
}

export function categoryOf(model: MalModel, type: string): string | null {
  return model.categories.find((c) => c.assets.some((a) => a.name === type))?.name ?? null;
}

/** A step as the asset sees it: own or inherited, with the type that declares it. */
export interface ResolvedStep extends MalStep {
  declaredBy: string;
  inherited: boolean;
}

/**
 * All attack steps and defenses of a type, including inherited ones (``extends``). A step that
 * re-declares an inherited one replaces it; with ``append_reaches`` (``+>``) its reaches are added.
 */
export function stepsOf(model: MalModel | null, type: string): ResolvedStep[] {
  if (!model) return [];
  const byName = new Map(assets(model).map((a) => [a.name, a]));
  const chain = lineage(model, type).reverse(); // root first
  const steps = new Map<string, ResolvedStep>();
  for (const t of chain) {
    for (const st of byName.get(t)?.attack_steps ?? []) {
      const prev = steps.get(st.name);
      const reaches = st.append_reaches && prev ? [...(prev.reaches ?? []), ...(st.reaches ?? [])] : st.reaches ?? [];
      steps.set(st.name, { ...st, reaches, declaredBy: t, inherited: t !== type });
    }
  }
  return [...steps.values()];
}

/** Asset type behind an association field seen from ``type`` (null if unknown). */
export function fieldTarget(model: MalModel, type: string, field: string): string | null {
  const types = lineage(model, type);
  const hit =
    model.associations.find((a) => a.right_field === field && types.includes(a.left_asset)) ??
    model.associations.find((a) => a.left_field === field && types.includes(a.right_asset));
  if (!hit) return null;
  return hit.right_field === field && types.includes(hit.left_asset) ? hit.right_asset : hit.left_asset;
}

/**
 * Where a ``reaches`` expression leads: the target asset type (same type for ``step``) and step.
 * Only the plain forms ``step`` and ``field.step`` / ``a.b.step`` are followed; other expressions
 * (set operators, transitive ``*``, type filters) are shown as text with ``type`` null.
 */
export function reachTarget(model: MalModel, type: string, expression: string): { type: string | null; step: string } {
  const parts = expression.trim().split(".");
  const step = parts[parts.length - 1];
  if (parts.length === 1) return { type, step };
  let current: string | null = type;
  for (const field of parts.slice(0, -1)) {
    if (!current || !/^[A-Za-z_]\w*$/.test(field)) return { type: null, step };
    current = fieldTarget(model, current, field);
  }
  return { type: current, step };
}

/** Attack-flow edges between asset types: some step of ``source`` reaches a step of ``target``. */
export function attackFlow(model: MalModel): { source: string; target: string; steps: string[] }[] {
  const flows = new Map<string, { source: string; target: string; steps: string[] }>();
  for (const a of assets(model)) {
    for (const st of stepsOf(model, a.name)) {
      for (const r of st.reaches ?? []) {
        const t = reachTarget(model, a.name, r);
        if (!t.type || t.type === a.name) continue;
        const key = `${a.name}->${t.type}`;
        const entry = flows.get(key) ?? { source: a.name, target: t.type, steps: [] };
        entry.steps.push(`${st.name} → ${t.step}`);
        flows.set(key, entry);
      }
    }
  }
  return [...flows.values()];
}

/** "Exponential(0.1)", "HardAndCertain", or "" when the step has no TTC. */
export function ttcText(ttc: MalStep["ttc"]): string {
  if (!ttc) return "";
  return ttc.parameters.length ? `${ttc.distribution}(${ttc.parameters.join(", ")})` : ttc.distribution;
}
