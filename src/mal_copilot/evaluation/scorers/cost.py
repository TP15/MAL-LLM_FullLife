"""Cost and time scorer (FR-26): tokens, calls and latency from the token ledger of the unit's run."""

from __future__ import annotations

from collections import defaultdict

from mal_copilot.evaluation.clients import stage_purpose
from mal_copilot.evaluation.scorers.base import JudgeSession, ScoreOutput, Scorer, ScoringEnv, Target, Value


class CostScorer(Scorer):
    name = "cost"

    def applies(self, target: Target) -> bool:
        return target.run is not None

    def score(self, target: Target, env: ScoringEnv, judge: JudgeSession | None) -> ScoreOutput:
        assert target.run is not None
        ledger = target.run.token_ledger
        sums: dict[str, int] = defaultdict(int)
        for e in ledger:
            stage = e.stage.value if e.stage else "none"
            for key in (f"stage:{stage}", f"purpose:{stage}:{stage_purpose(e.purpose)}"):
                sums[f"{key}:input_tokens"] += e.input_tokens
                sums[f"{key}:output_tokens"] += e.output_tokens
                sums[f"{key}:calls"] += 1
        values: dict[str, Value] = {
            "calls": len(ledger),
            "failed_calls": sum(1 for e in ledger if not e.succeeded),
            "input_tokens": sum(e.input_tokens for e in ledger),
            "output_tokens": sum(e.output_tokens for e in ledger),
            "cached_tokens": sum(e.cached_tokens for e in ledger),
            "latency_s": round(sum(e.latency_ms for e in ledger) / 1000, 3),
        }
        values |= dict(sorted(sums.items()))
        # time to the first compilable language: model latency up to and including the call that produced
        # the first passing version (wall-clock times of evaluation runs include queueing, so not used)
        versions = target.dsl_versions()
        first_ok = next((a for a in versions if a.validation and a.validation.passed), None)
        if first_ok is not None:
            before = [e for e in ledger if e.timestamp <= first_ok.created_at]
            values["time_to_first_compilable_s"] = round(sum(e.latency_ms for e in before) / 1000, 3)
        else:
            values["time_to_first_compilable_s"] = None
        return ScoreOutput(values=values)
