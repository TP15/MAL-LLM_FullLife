"""Metric formulas of the evaluation (pure functions, no I/O).

Everything that turns counts or judge answers into a number of a paper table lives here, so that
the formulas are code (FR-22, FR-29) and can be tested against the ER 2025 values (NFR-7).
"""

from __future__ import annotations

import math
import statistics
from collections import Counter
from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

LEVELS = ("LOW", "MEDIUM", "HIGH")


@dataclass(frozen=True)
class PRF:
    precision: float
    recall: float
    f1: float


def prf(matched: int, reference_only: int, generated_only: int) -> PRF:
    """ExPerT metrics as in ER 2025: P = m / (m + gen_only), R = m / (m + ref_only), F1 harmonic."""
    precision = matched / (matched + generated_only) if matched + generated_only else 0.0
    recall = matched / (matched + reference_only) if matched + reference_only else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return PRF(precision, recall, f1)


def normalise_level(value: str | None) -> str | None:
    """``"High"`` / ``"medium"`` / ``"LOW "`` -> ``HIGH`` / ``MEDIUM`` / ``LOW``; anything else ``None``."""
    if value is None:
        return None
    text = value.strip().upper()
    return text if text in LEVELS else None


def median_level(levels: Iterable[str | None]) -> str | None:
    """Ordinal median of LOW/MEDIUM/HIGH (lower median for an even count); ``None`` if empty."""
    ranks = sorted(LEVELS.index(v) for v in (normalise_level(x) for x in levels) if v is not None)
    if not ranks:
        return None
    return LEVELS[ranks[(len(ranks) - 1) // 2]]


def jaccard(a: set[Any], b: set[Any]) -> float:
    return len(a & b) / len(a | b) if a | b else 1.0


def median_range(values: Sequence[float | int | None]) -> tuple[float | None, float | None, float | None]:
    """``(median, min, max)`` over the non-missing values (FR-29)."""
    present = [float(v) for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]
    if not present:
        return None, None, None
    return statistics.median(present), min(present), max(present)


def majority(values: Sequence[Hashable | None]) -> Hashable | None:
    """The value given by a strict majority of the non-missing answers, else ``None`` (uncertain)."""
    present = [v for v in values if v is not None]
    if not present:
        return None
    value, count = Counter(present).most_common(1)[0]
    return value if count * 2 > len(present) else None


def krippendorff_alpha(
    units: Sequence[Sequence[Hashable | None]], level: str = "nominal", order: Sequence[Hashable] = ()
) -> float | None:
    """Krippendorff's alpha for ``units`` (one row of coder values per unit, ``None`` = missing).

    ``level`` is ``nominal`` or ``ordinal`` (``order`` gives the ranks of the ordinal values).
    Units with fewer than two values are not pairable and are ignored. Returns ``None`` when no
    pairable unit exists and ``1.0`` when all values are identical (no expected disagreement).
    """
    pairable = [[v for v in u if v is not None] for u in units]
    pairable = [u for u in pairable if len(u) >= 2]
    if not pairable:
        return None
    values = sorted(
        {v for u in pairable for v in u}, key=lambda v: (order.index(v) if v in order else 0, str(v))
    )
    # coincidence matrix
    coincidence: dict[tuple[Hashable, Hashable], float] = {}
    for u in pairable:
        m = len(u)
        counts = Counter(u)
        for c in counts:
            for k in counts:
                pairs = counts[c] * (counts[k] - (1 if c == k else 0))
                if pairs:
                    coincidence[(c, k)] = coincidence.get((c, k), 0.0) + pairs / (m - 1)
    n_c = {c: sum(coincidence.get((c, k), 0.0) for k in values) for c in values}
    n = sum(n_c.values())
    if n <= 1:
        return None

    def delta(c: Hashable, k: Hashable) -> float:
        if c == k:
            return 0.0
        if level == "nominal":
            return 1.0
        if level == "ordinal":
            i, j = sorted((values.index(c), values.index(k)))
            inner = sum(n_c[values[g]] for g in range(i, j + 1)) - (n_c[c] + n_c[k]) / 2
            return inner**2
        raise ValueError(f"unknown level {level!r}")

    observed = sum(coincidence.get((c, k), 0.0) * delta(c, k) for c in values for k in values)
    expected = sum(n_c[c] * n_c[k] * delta(c, k) for c in values for k in values) / (n - 1)
    if expected == 0:
        return 1.0
    return 1.0 - observed / expected
