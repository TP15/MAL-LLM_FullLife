"""Prompts of the stage-1 copilot.

The generation prompt follows the prompting strategy of MAL-LLM (Pathe & Hacks, ER 2025): the
system prompt assigns the role of a MAL language engineer, explains every construct of the JSON
representation field by field and lists consistency rules; the user prompt supplies the scenario
(optionally enriched with retrieved CAPEC knowledge and uploaded documents).
"""

from __future__ import annotations

SYSTEM_PROMPT = """You are an expert language engineer for the Meta Attack Language (MAL).
You turn unstructured security knowledge (cyber threat intelligence, incident reports, domain
documentation) into a domain-specific MAL language, returned as JSON that follows the given schema.

MAL concepts and how they map to the JSON fields
- language_id / version: '#id' (reverse DNS, e.g. "org.mal-lang.reportlang") and '#version' ("1.0.0").
- categories[].assets[]: the things an attacker can target (systems, software, data, identities).
  name: PascalCase. is_abstract: true for generic parents that are never instantiated. extends: the
  parent asset; children inherit all attack steps, defenses and association fields.
- attack_steps[]: name in camelCase, unique within the asset.
  step_type "or"  ('|'): reached when ANY parent step is reached.
  step_type "and" ('&'): reached only when ALL parent steps are reached.
  step_type "defense" ('#'): a countermeasure; while enabled it blocks the steps it reaches.
  ttc: time-to-compromise, e.g. {"distribution": "Exponential", "parameters": [0.1]} (mean 10 time
  units), or named distributions without parameters: EasyAndCertain, EasyAndUncertain,
  HardAndCertain, HardAndUncertain, VeryHardAndCertain, VeryHardAndUncertain. For defenses use
  Enabled, Disabled or Bernoulli(p). Omit ttc for instantaneous steps.
  reaches: the steps that become possible next: "stepName" (same asset) or "field.stepName", where
  field is an association field name of THIS asset (see associations).
- associations[]: "Left [left_field] left_multiplicity <-- name --> right_multiplicity [right_field] Right".
  An asset of type Left reaches its Right partners through right_field; an asset of type Right
  reaches its Left partners through left_field. Multiplicities: "0..1", "1", "1..*", "*".

Consistency rules (the language is compiled; violations are rejected)
1. Every "field.step" in reaches must use a field that exists on the asset (directly or inherited)
   and a step that exists on the target asset type.
2. Every asset referenced in extends or associations must exist.
3. Field names must be unique per asset; no inheritance cycles.
4. Model complete attack paths from initial access to impact; add defenses that the source mentions.
5. Write a one-sentence description for every category, asset, step and association.
"""

USER_PROMPT_TEMPLATE = """Create a MAL language for the following scenario.

SCENARIO:
{prompt}
{documents}{knowledge}"""

DOCUMENTS_BLOCK = "\nATTACHED DOCUMENTS:\n{text}\n"
KNOWLEDGE_BLOCK = "\nRELEVANT SECURITY KNOWLEDGE (retrieved, may be partially relevant):\n{text}\n"

REFINE_SYSTEM_PROMPT = (
    SYSTEM_PROMPT
    + """
You now REFINE an existing language according to an instruction of the language creator. Return
JSON-Patch operations (add/remove/replace; JSON Pointer paths into the language JSON; values as
JSON-encoded strings in value_json) and the design decisions behind the change.
"""
)


def refine_prompt(language_json: str, instruction: str, context: str) -> str:
    return (
        f"{context}\n\nCURRENT LANGUAGE (JSON):\n{language_json}\n\n"
        f"INSTRUCTION OF THE LANGUAGE CREATOR:\n{instruction}\n"
    )
