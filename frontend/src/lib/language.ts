// Helpers on the stage-1 language JSON (MALModel, src/mal_copilot/stages/stage1_dsl/mal_schema.py).
// Association syntax: Left [leftField] <-- Name --> [rightField] Right. The field written next to an
// asset is that asset's own role, so an instance link "source --field--> target" uses the field that
// is written next to the *target* type: field == rightField when the source is on the left side.

export interface MalAssociation {
  name: string;
  left_asset: string;
  left_field: string;
  right_asset: string;
  right_field: string;
}
export interface MalModel {
  language_id: string;
  version: string;
  categories: { name: string; assets: { name: string; is_abstract: boolean; extends: string | null }[] }[];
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
