"""Silent defects of the historical baseline (A-ROLE, D-079; legacy_comparison findings 2 and 3).

The legacy representation can change the meaning of an answer without any compiler noticing it. This scorer
compares the raw JSON answer of a baseline unit (kept in the unit's recording, FR-18) with the ``.mal`` source
that the legacy transpiler produced from it, deterministically:

* ``and_to_or`` - steps the answer marks as AND (``AND``/``&`` in any spelling) that became OR (``|``) steps,
* ``unknown_step_type`` - steps with a type that is neither AND nor OR; the transpiler silently makes them OR,
* ``ttc_order_mismatch`` - distributions whose emitted arguments are not the answer's parameters in MAL order
  (``Binomial(n, p)``, ``Gamma(k, θ)``, ...),
* ``ttc_variance_as_sd`` - ``TruncatedNormal`` distributions: the legacy schema asks for the variance, which
  the transpiler writes where MAL expects the standard deviation,
* ``ttc_params_dropped`` - distributions with parameters that their type does not use (silently dropped).

``silent_defects`` is their sum. Copilot units have no baseline answer and get ``baseline_answer = False``.
"""

from __future__ import annotations

import json
import re
from typing import Any

from mal_copilot.evaluation import baseline_legacy
from mal_copilot.evaluation.scorers.base import JudgeSession, ScoreOutput, Scorer, ScoringEnv, Target, Value

#: parameters of each legacy distribution in MAL order (field names of the legacy schema)
MAL_ORDER: dict[str, tuple[str, ...]] = {
    "Bernoulli": ("p",),
    "Binomial": ("n", "p"),
    "Exponential": ("lambda_",),
    "Gamma": ("k", "theta"),
    "LogNormal": ("mu", "sigma"),
    "Pareto": ("x", "alpha"),
    "TruncatedNormal": ("mu", "variance"),
    "Uniform": ("a", "b"),
}
PARAMS = ("p", "n", "lambda_", "k", "theta", "mu", "sigma", "x", "alpha", "variance", "a", "b")
_ASSET = re.compile(r"^\s*(?:abstract\s+)?asset\s+(\w+)")
_STEP = re.compile(r"^\s*([|&])\s+(\w+)(?:\s*\[(\w+)\(([^)]*)\)\])?")
_AND = {"AND", "&"}
_OR = {"OR", "|"}


def baseline_answer(target: Target, env: ScoringEnv) -> str | None:
    unit = target.unit
    if not unit.recording_uri or not unit.recording_sha256:
        return None
    data = json.loads(env.blobs.get(unit.recording_uri, unit.recording_sha256))
    keys = sorted(k for k in data if k.startswith("dsl/eval_baseline/") and k.endswith(".json"))
    return data[keys[0]] if keys else None


def emitted_steps(source: str) -> dict[tuple[str, str], tuple[str, str | None, list[str]]]:
    """(asset, step) -> (operator, distribution, arguments) of the transpiled language."""
    out: dict[tuple[str, str], tuple[str, str | None, list[str]]] = {}
    asset = ""
    for line in source.splitlines():
        if m := _ASSET.match(line):
            asset = m[1]
        elif (m := _STEP.match(line)) and asset:
            args = [a.strip() for a in m[4].split(",")] if m[4] is not None else []
            out[(asset, m[2])] = (m[1], m[3], args)
    return out


def _same(emitted: str, expected: Any) -> bool:
    try:
        return float(emitted) == float(expected)
    except (TypeError, ValueError):
        return str(emitted) == str(expected)


def defects(answer: dict[str, Any], source: str) -> dict[str, int]:
    steps = emitted_steps(source)
    counts = dict.fromkeys(
        (
            "steps",
            "and_steps",
            "and_to_or",
            "unknown_step_type",
            "ttc",
            "ttc_order_mismatch",
            "ttc_variance_as_sd",
            "ttc_params_dropped",
        ),
        0,
    )
    for asset in answer.get("asset_definitions") or []:
        for step in asset.get("attack_steps") or []:
            counts["steps"] += 1
            raw = str(step.get("attackstep_type", "")).strip()
            emitted = steps.get((asset.get("asset_name", ""), step.get("attackstep_name", "")))
            op = emitted[0] if emitted else None
            if raw.upper() in _AND:
                counts["and_steps"] += 1
                counts["and_to_or"] += op == "|"
            elif raw.upper() not in _OR:
                counts["unknown_step_type"] += 1
            dist = step.get("ttc_distribution")
            if not dist:
                continue
            counts["ttc"] += 1
            kind = str(dist.get("type", ""))
            used = MAL_ORDER.get(kind, ())
            counts["ttc_variance_as_sd"] += kind == "TruncatedNormal"
            counts["ttc_params_dropped"] += any(dist.get(p) is not None and p not in used for p in PARAMS)
            if used and emitted and emitted[1] == kind:
                expected = [dist.get(p) for p in used]
                args = emitted[2]
                ok = len(args) == len(expected) and all(
                    _same(a, e) for a, e in zip(args, expected, strict=False)
                )
                counts["ttc_order_mismatch"] += not ok
    counts["silent_defects"] = sum(
        counts[k]
        for k in (
            "and_to_or",
            "unknown_step_type",
            "ttc_order_mismatch",
            "ttc_variance_as_sd",
            "ttc_params_dropped",
        )
    )
    return counts


class LegacyDefectsScorer(Scorer):
    name = "legacy_defects"

    def applies(self, target: Target) -> bool:
        return target.run is not None

    def score(self, target: Target, env: ScoringEnv, judge: JudgeSession | None) -> ScoreOutput:
        answer = baseline_answer(target, env)
        if answer is None:
            return ScoreOutput(values={"baseline_answer": False})
        values: dict[str, Value] = {"baseline_answer": True, "produced": target.source is not None}
        if target.source is None:
            return ScoreOutput(values=values)
        model = baseline_legacy.MALModel.model_validate_json(answer, by_alias=True, by_name=True)
        values |= defects(model.model_dump(), target.source)
        return ScoreOutput(values=values)
