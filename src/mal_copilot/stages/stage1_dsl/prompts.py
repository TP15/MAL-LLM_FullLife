"""Prompts of the stage-1 copilot.

The generation prompt follows the prompting strategy of MAL-LLM (Pathe & Hacks, ER 2025; original in
``MAL-LLM Backend/deployment_folder/main.py``): the system prompt assigns the role of a MAL language
engineer, explains every construct of the JSON representation field by field and lists consistency
rules; the user prompt supplies the scenario (optionally enriched with retrieved CAPEC knowledge and
uploaded documents). Compared with the original prompt, the role-name explanation of associations
is corrected (see ``docs/notes/legacy_comparison.md``) and the defense semantics of MAL are stated
explicitly; the original rules "no attacker asset" and "no empty assets" are kept. Rule 10 lets the
size of the language follow the source (D-038). With a base language (D-042) the system prompt gains
:func:`base_language_block`: the copilot writes an extension that inherits from the base instead of
redefining it.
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
  step_type "defense" ('#'): a countermeasure. In MAL an ENABLED defense blocks the AND steps it
  reaches; an OR step stays reachable through its other parents. Therefore a guarded step must be
  an AND step whose parents are the enabling attack step and the defense, e.g. 'connect ->
  exploitVulnerability', 'patched -> exploitVulnerability', step_type of exploitVulnerability "and".
  ttc: time-to-compromise, e.g. {"distribution": "Exponential", "parameters": [0.1]} (mean 10 time
  units), or named distributions without parameters: EasyAndCertain, EasyAndUncertain,
  HardAndCertain, HardAndUncertain, VeryHardAndCertain, VeryHardAndUncertain. For defenses use
  Enabled, Disabled or Bernoulli(p). Omit ttc for instantaneous steps.
  reaches: the steps that become possible next: "stepName" (same asset) or "field.stepName", where
  field is an association field name of THIS asset (see associations).
- associations[]: "Left [left_field] left_multiplicity <-- name --> right_multiplicity [right_field] Right".
  The field written next to an asset is the ROLE OF THAT ASSET: an asset of type Left reaches its
  Right partners through right_field; an asset of type Right reaches its Left partners through
  left_field. Example: "Network [networks] * <-- NetworkAccess --> * [hosts] Host" means a Network
  reaches its hosts via "hosts.connect" and a Host reaches its networks via "networks.access".
  Multiplicities: "0..1", "1", "1..*", "*".

Consistency rules (the language is compiled; violations are rejected)
1. Every "field.step" in reaches must use a field that exists on the asset (directly or inherited)
   and a step that exists on the target asset type.
2. Every asset referenced in extends or associations must exist.
3. Field names must be unique per asset; no inheritance cycles.
4. Model complete attack paths from initial access to impact; add defenses that the source mentions.
5. Write a one-sentence description for every category, asset, step and association.
6. Do not create an Attacker asset: attack steps belong to the asset on which they are performed.
7. Do not create empty assets: every concrete asset has at least one attack step (own or inherited).
8. Names are identifiers (letters, digits, underscore). Reserved words must not be used as names:
   C, I, A, E, let, include, abstract, asset, category, associations, extends, info.
9. Use realistic TTCs; prefer the named distributions when the source gives no numbers.
10. Let the size of the language follow the source: model every asset, attack step and defense it
    names. Do not merge, abbreviate or leave out elements to keep the language short.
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
If OPEN QUESTIONS are listed and your change settles one of them, add it to answered_questions
(question_id exactly as listed, a one-sentence answer naming the new or changed elements). Leave
answered_questions empty otherwise; the supervisor confirms every proposed answer.
"""
)


BASE_LANGUAGE_RULES = """
BASE LANGUAGE
This language EXTENDS an existing MAL language, summarised below. The base is appended to your
language automatically; return ONLY the extension. Rules (they override rules 7 and 10 where they differ):
B1. Never redefine a base asset or association: your asset names must differ from every base asset name.
B2. Reuse the base: use base assets directly in associations and reach their steps through fields.
    Create a new asset only for a concept the base does not cover, and let it extend the most
    specific fitting base asset ("extends": "<BaseAsset>") so that it inherits steps, defenses and
    association fields. A new asset with only inherited steps is fine when the concept needs its own type.
B3. To add behaviour to an inherited step, re-declare it in your child asset with the same name and
    step_type and "append_reaches": true; its reaches are ADDED to the inherited ones ('+>'). Without
    append_reaches a re-declared step REPLACES the inherited reaches - do that only on purpose.
B4. "field.step" may use association fields inherited from base parents and steps of base assets.
B5. Model with new elements what the source names and the base does not cover; do not copy base
    elements into your language.
B6. language_id is a new identifier of the extension (e.g. "org.example.icslang"), version "1.0.0".

BASE LANGUAGE SUMMARY:
{summary}
"""


def base_language_block(summary: str) -> str:
    return BASE_LANGUAGE_RULES.format(summary=summary)


def refine_prompt(language_json: str, instruction: str, context: str, questions: str = "") -> str:
    text = (
        f"{context}\n\nCURRENT LANGUAGE (JSON):\n{language_json}\n\n"
        f"INSTRUCTION OF THE LANGUAGE CREATOR:\n{instruction}\n"
    )
    if questions:
        text += f"\nOPEN QUESTIONS (answer only those your change settles):\n{questions}\n"
    return text
