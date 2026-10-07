// Qualified element names (WP2): "Host", "Host.step", "Host.#defense", "assoc:Name", "inst:id",
// "inst:id.step". Two names match if they are equal or one is a prefix of the other at a "."
// boundary - the same rule as mal_copilot.lco.ids.matches.

import type { DesignDecision, GlossaryEntry } from "./types";

export function matches(a: string, b: string): boolean {
  if (a === b) return true;
  const [short, long] = a.length < b.length ? [a, b] : [b, a];
  return long.startsWith(short + ".");
}

export function decisionsFor(element: string, decisions: DesignDecision[]): DesignDecision[] {
  return decisions.filter((d) => d.affected_elements.some((e) => matches(e, element)));
}

export function glossaryFor(element: string, glossary: GlossaryEntry[]): GlossaryEntry | undefined {
  return glossary.find((g) => g.element === element) ?? glossary.find((g) => matches(g.element, element));
}

/** "inst:customer-db.exfiltrate" -> {asset: "customer-db", step: "exfiltrate"} */
export function splitInstanceStep(name: string): { asset: string; step: string | null } {
  const bare = name.startsWith("inst:") ? name.slice(5) : name;
  const dot = bare.indexOf(".");
  return dot < 0 ? { asset: bare, step: null } : { asset: bare.slice(0, dot), step: bare.slice(dot + 1) };
}

export function instanceStep(asset: string, step: string): string {
  return `inst:${asset}.${step}`;
}

const ELEMENT = /^(inst:[a-z0-9][a-z0-9_-]*(\.[#A-Za-z_][\w]*)?|assoc:[A-Za-z_]\w*|[A-Z]\w*(\.#?[A-Za-z_]\w*)?)$/;

/** True if a token looks like a qualified element name (rendered as a chip). */
export function isElementName(token: string): boolean {
  return ELEMENT.test(token);
}
