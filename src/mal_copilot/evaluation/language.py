"""Deterministic facts about a ``.mal`` language for the scorers (FR-19, Q2 Jaccard).

* :func:`language_size` - lines, assets, attack steps, defenses, associations; from the compiled
  language when it compiles, else from a line-based count (languages with syntax errors, e.g. the
  Base-LLM output of ER 2025, still get a size).
* :func:`language_elements` - the qualified element set (``Asset``, ``Asset.step``, ``Asset.#defense``,
  ``assoc:Name``) used for the Jaccard similarity with the ER 2025 output.
* :func:`langspec_to_model` - mal-toolbox language spec -> copilot ``MALModel`` (used to build offline
  fixtures from reference languages; not used for scoring).
"""

from __future__ import annotations

import re
from typing import Any

from mal_copilot.stages.stage1_dsl.mal_schema import MALModel
from mal_copilot.validators.malc import compile_mal

_ASSET = re.compile(r"^\s*(abstract\s+)?asset\s+\w+", re.M)
_STEP = re.compile(r"^\s*(\||&|E|!E)\s+\w+", re.M)
_DEFENSE = re.compile(r"^\s*#\s*\w+", re.M)
_HEADER = re.compile(r"^\s*#\s*(id|version)\s*:", re.M)
_ASSOC = re.compile(r"<--\s*\w+\s*-->")


def compiled_spec(source: str) -> dict[str, Any] | None:
    try:
        spec, _ = compile_mal(source)
    except Exception:
        return None
    return spec if isinstance(spec, dict) else None


def language_size(source: str) -> dict[str, int | bool]:
    lines = sum(1 for ln in source.splitlines() if ln.strip())
    spec = compiled_spec(source)
    if spec is not None:
        steps = [s for a in spec["assets"] for s in a["attackSteps"]]
        return {
            "lines": lines,
            "assets": len(spec["assets"]),
            "attack_steps": sum(1 for s in steps if s["type"] != "defense"),
            "defenses": sum(1 for s in steps if s["type"] == "defense"),
            "associations": len(spec["associations"]),
            "size_from_compiler": True,
        }
    return {
        "lines": lines,
        "assets": len(_ASSET.findall(source)),
        "attack_steps": len(_STEP.findall(source)),
        "defenses": len(_DEFENSE.findall(source)) - len(_HEADER.findall(source)),
        "associations": len(_ASSOC.findall(source)),
        "size_from_compiler": False,
    }


def language_elements(source: str) -> set[str] | None:
    """Qualified element names, or ``None`` if the language does not compile."""
    spec = compiled_spec(source)
    if spec is None:
        return None
    elements: set[str] = set()
    for asset in spec["assets"]:
        elements.add(asset["name"])
        for step in asset["attackSteps"]:
            sep = ".#" if step["type"] == "defense" else "."
            elements.add(f"{asset['name']}{sep}{step['name']}")
    elements |= {f"assoc:{a['name']}" for a in spec["associations"]}
    return elements


# ---- language spec -> MALModel (offline fixtures) ------------------------------------------------------


def _expr(expr: dict[str, Any]) -> str | None:
    kind = expr.get("type")
    if kind == "attackStep":
        return str(expr["name"])
    if kind == "field":
        return str(expr["name"])
    if kind == "collect":
        lhs, rhs = _expr(expr["lhs"]), _expr(expr["rhs"])
        return f"{lhs}.{rhs}" if lhs and rhs else None
    return None  # set operations, transitive steps, subtype filters: not needed for fixtures


def _multiplicity(m: dict[str, Any]) -> str:
    low, high = m.get("min", 0), m.get("max")
    if high == 1:
        return "1" if low == 1 else "0..1"
    return "1..*" if low >= 1 else "*"


def langspec_to_model(spec: dict[str, Any]) -> MALModel:
    categories: dict[str, list[dict[str, Any]]] = {}
    for asset in spec["assets"]:
        steps = []
        for step in asset["attackSteps"]:
            if step["type"] not in ("or", "and", "defense"):
                continue
            ttc = step.get("ttc")
            reaches = [
                e for e in (_expr(x) for x in ((step.get("reaches") or {}).get("stepExpressions") or [])) if e
            ]
            steps.append(
                {
                    "name": step["name"],
                    "step_type": step["type"],
                    "description": (step.get("meta") or {}).get("user", step["name"]),
                    "ttc": (
                        {"distribution": ttc["name"], "parameters": list(ttc.get("arguments") or [])}
                        if ttc and ttc.get("type") == "function"
                        else None
                    ),
                    "reaches": reaches,
                }
            )
        categories.setdefault(asset["category"], []).append(
            {
                "name": asset["name"],
                "description": (asset.get("meta") or {}).get("user", asset["name"]),
                "is_abstract": asset["isAbstract"],
                "extends": asset.get("superAsset"),
                "attack_steps": steps,
            }
        )
    return MALModel.model_validate(
        {
            "language_id": spec["defines"].get("id", "org.mal-lang.eval"),
            "version": spec["defines"].get("version", "1.0.0"),
            "categories": [
                {"name": name, "description": name, "assets": assets} for name, assets in categories.items()
            ],
            "associations": [
                {
                    "name": a["name"],
                    "description": a["name"],
                    "left_asset": a["leftAsset"],
                    "left_field": a["leftField"],
                    "left_multiplicity": _multiplicity(a["leftMultiplicity"]),
                    "right_asset": a["rightAsset"],
                    "right_field": a["rightField"],
                    "right_multiplicity": _multiplicity(a["rightMultiplicity"]),
                }
                for a in spec["associations"]
            ],
        }
    )
