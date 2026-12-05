"""Replay scorer (Q10): byte equality of offline replays and the seed spread of the reference models."""

from __future__ import annotations

from mal_copilot.evaluation.scorers.base import JudgeSession, ScoreOutput, Scorer, ScoringEnv, Target


class ReplayScorer(Scorer):
    name = "replay"

    def score(self, target: Target, env: ScoringEnv, judge: JudgeSession | None) -> ScoreOutput:
        from mal_copilot.evaluation.replay import seed_spread

        unit = target.unit
        if unit.unit_id.startswith("seeds|"):
            return ScoreOutput(values=dict(seed_spread(target.case, target.seeds)))
        outcome = unit.outcome or ""
        return ScoreOutput(
            values={
                "replay_identical": outcome.endswith("replay identical"),
                "replay_outcome": outcome.split(";", 1)[0],
            }
        )
