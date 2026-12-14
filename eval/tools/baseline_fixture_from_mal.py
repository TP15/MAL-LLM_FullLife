"""Offline fixture of the historical baseline for a MITRE case (D-069).

The fake provider needs a recorded legacy-schema answer to run the baseline pipeline offline. For T1-T5 no
such answer was recorded in ER 2025 (only the transpiled ``.mal``), so this tool converts the ER 2025 output
``references/mal_llm_er2025.mal`` back into the legacy JSON schema. The fixture only makes Q2 runnable
offline (tests, demos); real runs call the model. Usage:

    uv run python eval/tools/baseline_fixture_from_mal.py eval/cases/T1
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

PARAMS = {
    "Exponential": ["λ"],
    "Gamma": ["k", "theta"],
    "LogNormal": ["μ", "σ"],
    "Uniform": ["a", "b"],
    "Bernoulli": ["p"],
    "Binomial": ["n", "p"],
    "Pareto": ["x", "alpha"],
    "TruncatedNormal": ["μ", "σ²"],
}
ALL = ["p", "n", "λ", "k", "theta", "μ", "σ", "x", "alpha", "σ²", "a", "b"]
STEP = re.compile(r"([|&#])\s*(\w+)\s*(?:\[([^\]]*)\])?\s*(?:->\s*(.*))?$")


def _targets(text: str) -> list[dict[str, str | None]]:
    out: list[dict[str, str | None]] = []
    for t in (x.strip() for x in text.split(",") if x.strip()):
        role, _, step = t.rpartition(".")
        out.append({"target_attack_step_name": step, "target_asset_role": role or None})
    return out


def _ttc(text: str | None) -> dict[str, object] | None:
    if not text:
        return None
    m = re.fullmatch(r"(\w+)\(([^)]*)\)", text.strip())
    if not m or m[1] not in PARAMS:
        return None
    values = [float(v) for v in m[2].split(",")]
    dist: dict[str, object] = {"type": m[1], **dict.fromkeys(ALL)}
    for name, value in zip(PARAMS[m[1]], values, strict=False):
        dist[name] = int(value) if name == "n" else value
    return dist


def convert(source: str) -> dict[str, object]:
    meta = {
        "language_version": (re.search(r'#version:\s*"([^"]+)"', source) or [None, "1.0.0"])[1],
        "language_name": (re.search(r'#id:\s*"([^"]+)"', source) or [None, "example.lang"])[1],
        "description": None,
    }
    categories: list[dict[str, object]] = []
    assets: list[dict[str, object]] = []
    associations: list[dict[str, str]] = []
    category = asset = None
    in_assoc = False
    for raw in source.splitlines():
        line = raw.strip()
        if m := re.match(r"category (\w+)", line):
            category = m[1]
            categories.append({"category_name": category, "description": None})
        elif m := re.match(r"(abstract )?asset (\w+)(?: extends (\w+))?", line):
            asset = {
                "asset_name": m[2],
                "is_abstract": bool(m[1]),
                "extends": m[3],
                "category": category,
                "attack_steps": [],
                "defenses": [],
            }
            assets.append(asset)
        elif line.startswith("associations"):
            in_assoc = True
        elif in_assoc and (m := re.match(r"(\w+) \[(\w+)\] (\S+) <-- (\w+) --> (\S+) \[(\w+)\] (\w+)", line)):
            associations.append(
                {
                    "association_name": m[4],
                    "end1_asset_type": m[1],
                    "end1_role_name": m[2],
                    "end1_multiplicity": m[3],
                    "end2_asset_type": m[7],
                    "end2_role_name": m[6],
                    "end2_multiplicity": m[5],
                }
            )
        elif asset is not None and (m := STEP.match(line)):
            targets = _targets(m[4] or "") or None
            if m[1] == "#":
                asset["defenses"].append({"defense_name": m[2], "reaches_if_false": targets})  # type: ignore[union-attr]
            else:
                asset["attack_steps"].append(  # type: ignore[union-attr]
                    {
                        "attackstep_name": m[2],
                        "attackstep_type": "AND" if m[1] == "&" else "OR",
                        "ttc_distribution": _ttc(m[3]),
                        "reaches": targets,
                    }
                )
    return {
        "meta": meta,
        "category_definitions": categories,
        "asset_definitions": assets,
        "association_definitions": associations,
    }


def main(case_dir: str) -> None:
    case = Path(case_dir)
    data = convert((case / "references" / "mal_llm_er2025.mal").read_text(encoding="utf-8"))
    out = case / "fixtures" / "dsl" / "eval_baseline" / "1.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main(sys.argv[1])
