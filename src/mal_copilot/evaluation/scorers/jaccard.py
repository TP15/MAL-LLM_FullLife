"""Jaccard similarity of the element sets of a generated language and the ER 2025 output (Q2)."""

from __future__ import annotations

from mal_copilot.evaluation.language import language_elements
from mal_copilot.evaluation.metrics import jaccard
from mal_copilot.evaluation.scorers.base import JudgeSession, ScoreOutput, Scorer, ScoringEnv, Target

REFERENCE = "mal_llm_er2025"


class JaccardScorer(Scorer):
    name = "jaccard"

    def applies(self, target: Target) -> bool:
        return target.case.has_reference(REFERENCE) and target.artefact != REFERENCE

    def score(self, target: Target, env: ScoringEnv, judge: JudgeSession | None) -> ScoreOutput:
        er = language_elements(target.case.reference_text(REFERENCE))
        gen = language_elements(target.source) if target.source else None
        values: dict[str, float | int | str | bool | None] = {
            "elements_generated": len(gen) if gen is not None else None,
            "elements_er2025": len(er) if er is not None else None,
            "jaccard": jaccard(gen, er) if gen is not None and er is not None else None,
        }
        if gen is not None and er is not None:
            values["shared"] = len(gen & er)
        return ScoreOutput(values=values)
