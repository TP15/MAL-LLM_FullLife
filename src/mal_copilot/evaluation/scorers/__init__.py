"""Scorers of the evaluation (FR-19 - FR-26). ``SCORERS`` maps the names used in experiment specs."""

from __future__ import annotations

from mal_copilot.evaluation.scorers.base import JudgeSession, ScoreOutput, Scorer, ScoringEnv, Target
from mal_copilot.evaluation.scorers.compiler import CompilerScorer
from mal_copilot.evaluation.scorers.cost import CostScorer
from mal_copilot.evaluation.scorers.expert import ExpertScorer
from mal_copilot.evaluation.scorers.jaccard import JaccardScorer
from mal_copilot.evaluation.scorers.legacy_defects import LegacyDefectsScorer
from mal_copilot.evaluation.scorers.lifecycle import LIFECYCLE_SCORERS
from mal_copilot.evaluation.scorers.replay import ReplayScorer
from mal_copilot.evaluation.scorers.requirements import RequirementsScorer

SCORERS: dict[str, Scorer] = {
    s.name: s
    for s in (
        CompilerScorer(),
        CostScorer(),
        RequirementsScorer(),
        ExpertScorer(),
        JaccardScorer(),
        LegacyDefectsScorer(),
        *LIFECYCLE_SCORERS,
        ReplayScorer(),
    )
}

__all__ = ["SCORERS", "JudgeSession", "ScoreOutput", "Scorer", "ScoringEnv", "Target"]
