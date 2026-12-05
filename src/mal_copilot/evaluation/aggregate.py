"""Aggregation of score records (FR-29): deterministic, no significance tests.

* :func:`unit_value` - one number per unit: for judged scorers the headline of the judge matrix (mean of
  the judges of the other families, FR-23), else the scorer's value,
* :func:`summary` - per case, condition, scorer and metric: median and range over repetitions,
* :func:`paired_differences` - per case: differences between two conditions (e.g. context modes) paired by
  repetition, as median and range.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from mal_copilot.evaluation.judges import matrix_value
from mal_copilot.evaluation.metrics import median_level, median_range
from mal_copilot.evaluation.models import ScoreRecord

LEVEL_METRICS = {"content", "style"}


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    return None


@dataclass(frozen=True)
class UnitValue:
    value: float | str | None
    judge_min: float | None = None
    judge_max: float | None = None
    self_judged: float | None = None
    homologous_bias: float | None = None


def unit_value(records: Sequence[ScoreRecord], unit_id: str, scorer: str, metric: str) -> UnitValue:
    """Value of ``metric`` for one unit; judged scorers combine their judges (FR-23)."""
    rows = [r for r in records if r.unit_id == unit_id and r.scorer == scorer and r.error is None]
    plain = [r for r in rows if r.judge is None]
    if plain:
        v = plain[0].values.get(metric)
        return UnitValue(v if isinstance(v, str) else _number(v))
    judged = [r for r in rows if r.judge not in (None, "majority")]
    if not judged:
        return UnitValue(None)
    if metric in LEVEL_METRICS:
        return UnitValue(median_level(str(r.values.get(metric)) for r in judged))
    per_judge = {str(r.judge): _number(r.values.get(metric)) for r in judged}
    m = matrix_value(per_judge, judged[0].generator_family)
    present = [v for v in per_judge.values() if v is not None]
    return UnitValue(
        m.headline,
        min(present) if present else None,
        max(present) if present else None,
        m.self_judged,
        m.homologous_bias,
    )


@dataclass(frozen=True)
class Cell:
    """Median and range over the repetitions of one case x condition."""

    n: int
    median: float | str | None
    low: float | None
    high: float | None
    judge_low: float | None = None  # range of the per-judge values (judged scorers)
    judge_high: float | None = None


def cell(values: Sequence[UnitValue]) -> Cell:
    present = [v for v in values if v.value is not None]
    if present and isinstance(present[0].value, str):
        return Cell(len(present), median_level(str(v.value) for v in present), None, None)
    nums = [float(v.value) for v in present if isinstance(v.value, (int, float))]
    median, low, high = median_range(nums)
    jl = [v.judge_min for v in present if v.judge_min is not None]
    jh = [v.judge_max for v in present if v.judge_max is not None]
    return Cell(len(nums), median, low, high, min(jl) if jl else None, max(jh) if jh else None)


def units_by_cell(records: Sequence[ScoreRecord]) -> dict[tuple[str, str], list[str]]:
    cells: dict[tuple[str, str], set[str]] = defaultdict(set)
    for r in records:
        cells[(r.case_id, r.condition_id)].add(r.unit_id)
    return {k: sorted(v) for k, v in sorted(cells.items())}


def summary(records: Sequence[ScoreRecord], scorer: str, metric: str) -> dict[tuple[str, str], Cell]:
    """(case, condition) -> :class:`Cell` of ``scorer.metric``."""
    relevant = [r for r in records if r.scorer == scorer]
    return {
        key: cell([unit_value(relevant, u, scorer, metric) for u in units])
        for key, units in units_by_cell(relevant).items()
    }


def paired_differences(
    records: Sequence[ScoreRecord], scorer: str, metric: str, condition_a: str, condition_b: str
) -> dict[str, Cell]:
    """case -> median and range of (a - b), paired by repetition (FR-29)."""
    relevant = [r for r in records if r.scorer == scorer]
    by: dict[tuple[str, str, int], str] = {
        (r.case_id, r.condition_id, r.repetition): r.unit_id for r in relevant
    }
    out: dict[str, Cell] = {}
    for case in sorted({r.case_id for r in relevant}):
        diffs: list[UnitValue] = []
        for rep in sorted({k[2] for k in by if k[0] == case}):
            a, b = by.get((case, condition_a, rep)), by.get((case, condition_b, rep))
            if a is None or b is None:
                continue
            va = unit_value(relevant, a, scorer, metric).value
            vb = unit_value(relevant, b, scorer, metric).value
            if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
                diffs.append(UnitValue(float(va) - float(vb)))
        out[case] = cell(diffs)
    return out
