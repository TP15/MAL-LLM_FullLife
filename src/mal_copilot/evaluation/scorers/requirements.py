"""Requirements scorer for case R (FR-21).

Each judge decides for every catalogue requirement whether the language fulfils it, with an evidence quote
and the identifier of the element. Code then

* checks the quote: a quote that does not occur in the language (whitespace-insensitive) - or a missing
  quote for a "present" verdict - makes that judge's answer for the requirement invalid (counted, not
  repaired);
* derives two counts: ``lenient`` (the judge's verdict: semantically equivalent names accepted) and
  ``strict`` (requirements with ``strict_name`` additionally need one of their ``strict_names`` as the
  identifier or in the quote - the ER 2025 rule, e.g. REQ-15 needs "AuthData");
* semantic errors = number of requirements - present count.

The cross-judge record (``judge="majority"``) counts a requirement as present when a strict majority of the
valid judge answers says so; requirements without majority are ``uncertain`` (FR-24).
"""

from __future__ import annotations

import json
import re
from typing import Any

from mal_copilot.config import Settings
from mal_copilot.evaluation.cases import Case
from mal_copilot.evaluation.judges import RequirementsAnswer, RequirementVerdict
from mal_copilot.evaluation.metrics import majority
from mal_copilot.evaluation.models import Decision
from mal_copilot.evaluation.scorers.base import JudgeSession, ScoreOutput, Scorer, ScoringEnv, Target, Value

CATALOGUE_FIELDS = ("id", "section", "subsection", "item", "description", "notes")


def _norm(text: str) -> str:
    return " ".join(text.split())


def quote_occurs(quote: str, source: str) -> bool:
    return bool(_norm(quote)) and _norm(quote) in _norm(source)


def strict_ok(req: dict[str, Any], identifier: str, quote: str) -> bool:
    if not req.get("strict_name"):
        return True
    names = req.get("strict_names") or []
    return any(identifier == n or re.search(rf"\b{re.escape(n)}\b", quote) for n in names)


def build_prompt(env: ScoringEnv, catalogue: list[dict[str, Any]], source: str) -> tuple[str, str]:
    items = [{k: r[k] for k in CATALOGUE_FIELDS if k in r} for r in catalogue]
    prompt = (
        env.prompt("requirements/prompt.txt")
        .replace("[CATALOGUE_JSON]", json.dumps(items, indent=1, ensure_ascii=False))
        .replace("[MAL_CODE]", source)
    )
    return env.prompt("requirements/system.txt").strip(), prompt


class RequirementsScorer(Scorer):
    name = "requirements"
    judged = True

    def applies(self, target: Target) -> bool:
        return target.case.spec.kind == "stage1_requirements"

    def judge_calls(self, case: Case, settings: Settings) -> int:
        return 1

    def score(self, target: Target, env: ScoringEnv, judge: JudgeSession | None) -> ScoreOutput:
        assert judge is not None
        out = judge.out
        catalogue = target.case.catalogue
        if not target.source:
            out.values = {"requirements": len(catalogue), "produced": False}
            return out
        system, prompt = build_prompt(env, catalogue, target.source)
        answer = judge.ask(system, prompt, RequirementsAnswer, "requirements")
        verdicts: dict[str, RequirementVerdict] = {}
        for verdict in answer.verdicts:
            verdicts.setdefault(
                verdict.requirement_id, verdict
            )  # first answer counts; duplicates are ignored
        lenient = strict = invalid = missing = 0
        for req in catalogue:
            v: RequirementVerdict | None = verdicts.get(req["id"])
            present: bool | None
            present_strict: bool | None
            if v is None:
                missing += 1
                present = present_strict = None
            elif v.present and not quote_occurs(v.evidence_quote, target.source):
                invalid += 1
                present = present_strict = None
            else:
                present = v.present
                present_strict = present and strict_ok(req, v.identifier, v.evidence_quote)
            lenient += bool(present)
            strict += bool(present_strict)
            out.decisions.append(Decision(type="requirement_present", key=req["id"], value=present))
            out.decisions.append(
                Decision(type="requirement_present_strict", key=req["id"], value=present_strict)
            )
        n = len(catalogue)
        out.values = {
            "requirements": n,
            "present_lenient": lenient,
            "present_strict": strict,
            "semantic_errors_lenient": n - lenient,
            "semantic_errors_strict": n - strict,
            "invalid_answers": invalid,
            "missing_answers": missing,
        }
        return out

    def combine(self, case: Case, outputs: dict[str, ScoreOutput]) -> ScoreOutput | None:
        catalogue = case.catalogue
        if not outputs or not catalogue:
            return None
        out = ScoreOutput()
        values: dict[str, Value] = {"requirements": len(catalogue), "judges": len(outputs)}
        for kind, label in (("requirement_present", "lenient"), ("requirement_present_strict", "strict")):
            present = uncertain = 0
            for req in catalogue:
                answers = [
                    next((d.value for d in o.decisions if d.type == kind and d.key == req["id"]), None)
                    for o in outputs.values()
                ]
                verdict = majority(answers)
                present += verdict is True
                uncertain += verdict is None
                out.decisions.append(Decision(type=kind, key=req["id"], value=verdict))
            values[f"present_{label}"] = present
            values[f"semantic_errors_{label}"] = len(catalogue) - present
            values[f"uncertain_{label}"] = uncertain
        out.values = values
        return out
