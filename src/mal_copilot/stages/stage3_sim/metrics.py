"""Deterministic aggregation of simulation results (WP5 M5).

For every variant ``v`` and target ``t`` (over ``N`` iterations, horizon ``H``):

* ``p_success``      - share of iterations with ``T(t) <= H``
* ``ttc_mean``, ``ttc_median``, ``ttc_p10``, ``ttc_p90`` - statistics of ``T(t)`` over successful
  iterations (``null`` if there are none); quantiles use linear interpolation
* ``top_paths``      - the ``k`` most frequent critical paths with their relative frequency
* ``delta_p_success``, ``delta_ttc_mean`` - difference to the baseline (variants only)

The flat key space ``<variant>.<target>.<metric>`` (e.g. ``baseline.inst:db01.exfiltrate.p_success``)
is what the report copilot may reference through ``{{metric:<key>}}`` placeholders. All numbers in
the report therefore come from this module, never from the language model.
"""

from __future__ import annotations

import math
import statistics
from collections import Counter
from typing import Any

from mal_copilot.stages.stage3_sim.engine import RawResults


def _quantile(sorted_values: list[float], q: float) -> float:
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = (len(sorted_values) - 1) * q
    lower, upper = math.floor(position), math.ceil(position)
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * (position - lower)


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 6)


def aggregate(results: dict[str, RawResults], horizon: float, top_k: int = 3) -> dict[str, Any]:
    """Return ``{"variants": {...}, "flat": {key: number}}``."""
    variants: dict[str, Any] = {}
    flat: dict[str, float | None] = {}
    for name, raw in results.items():
        n = len(raw.iterations)
        targets = sorted(raw.iterations[0].times) if raw.iterations else []
        per_target: dict[str, Any] = {}
        for target in targets:
            times = sorted(it.times[target] for it in raw.iterations if it.times[target] <= horizon)
            paths = Counter(" -> ".join(it.paths[target]) for it in raw.iterations if target in it.paths)
            top = sorted(paths.items(), key=lambda kv: (-kv[1], kv[0]))[:top_k]
            stats: dict[str, Any] = {
                "iterations": n,
                "successes": len(times),
                "p_success": _round(len(times) / n if n else 0.0),
                "ttc_mean": _round(statistics.fmean(times)) if times else None,
                "ttc_median": _round(_quantile(times, 0.5)) if times else None,
                "ttc_p10": _round(_quantile(times, 0.1)) if times else None,
                "ttc_p90": _round(_quantile(times, 0.9)) if times else None,
                "top_paths": [{"path": p.split(" -> "), "frequency": _round(c / len(times))} for p, c in top],
            }
            per_target[target] = stats
            for metric in ("p_success", "ttc_mean", "ttc_median", "ttc_p10", "ttc_p90"):
                flat[f"{name}.{target}.{metric}"] = stats[metric]
            for i, entry in enumerate(stats["top_paths"], start=1):
                flat[f"{name}.{target}.path{i}_frequency"] = entry["frequency"]
        variants[name] = per_target

    baseline = variants.get("baseline", {})
    for name, per_target in variants.items():
        if name == "baseline":
            continue
        for target, stats in per_target.items():
            base = baseline.get(target)
            if base is None:
                continue
            stats["delta_p_success"] = _round(stats["p_success"] - base["p_success"])
            flat[f"{name}.{target}.delta_p_success"] = stats["delta_p_success"]
            if stats["ttc_mean"] is not None and base["ttc_mean"] is not None:
                stats["delta_ttc_mean"] = _round(stats["ttc_mean"] - base["ttc_mean"])
            else:
                stats["delta_ttc_mean"] = None
            flat[f"{name}.{target}.delta_ttc_mean"] = stats["delta_ttc_mean"]
    return {"horizon": horizon, "variants": variants, "flat": dict(sorted(flat.items()))}


def format_metric(key: str, value: float | None) -> str:
    """Human-readable rendering of one metric value (used by the report renderer)."""
    if value is None:
        return "n/a"
    if key.endswith("delta_p_success"):
        return f"{value * 100:+.1f} percentage points"
    if key.endswith(("p_success", "_frequency")):
        return f"{value * 100:.1f} %"
    if key.endswith("delta_ttc_mean"):
        return f"{value:+.2f} time units"
    return f"{value:.2f} time units"
