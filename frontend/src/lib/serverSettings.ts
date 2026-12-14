import type { ServerSetting } from "./types";

/** Editable text (or switch state) per setting key of the server settings page (D-074). */
export type Draft = Record<string, string | boolean>;

/** The form value of a setting: switches stay booleans, JSON is shown as text, ``null`` as an empty field. */
export function draftValue(field: ServerSetting): string | boolean {
  if (field.kind === "bool") return field.value === true;
  if (field.value === null || field.value === undefined) return "";
  if (field.kind === "json") return JSON.stringify(field.value);
  return String(field.value);
}

export function draftOf(fields: ServerSetting[]): Draft {
  return Object.fromEntries(fields.map((f) => [f.key, draftValue(f)]));
}

/**
 * The changed values to send with ``PUT /v1/settings`` and the keys whose JSON does not parse.
 * Numbers go as text (the server converts and checks them); an empty JSON field means ``{}``.
 */
export function valuesToSave(fields: ServerSetting[], draft: Draft, initial: Draft): { values: Record<string, unknown>; invalid: string[] } {
  const values: Record<string, unknown> = {};
  const invalid: string[] = [];
  for (const f of fields) {
    const v = draft[f.key];
    if (v === undefined || v === initial[f.key]) continue;
    if (f.kind === "json" && typeof v === "string") {
      try {
        values[f.key] = v.trim() ? JSON.parse(v) : {};
      } catch {
        invalid.push(f.key);
      }
      continue;
    }
    values[f.key] = v;
  }
  return { values, invalid };
}
