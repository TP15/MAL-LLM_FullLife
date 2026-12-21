"""How much a MAL language documents itself (D-085): info fields and comments.

* :func:`info_coverage` - per element kind (asset, attack step, defense, association, category) how many
  elements carry a non-empty ``user info``, ``developer info`` or ``modeler info``. Deterministic, from the
  compiled language (mal-toolbox ``meta``). Used for the descriptive measurement of reference and legacy
  languages (``eval/tools/measure_info_fields.py``).
* :func:`comment_lines` - lines of ``//`` and ``/* */`` comments in the source (the compiler drops them).
* :func:`strip_documentation` - the same language with every description emptied, so the transpiled source
  carries no ``user info`` (B-DOC: the reference language without its own rationale).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from mal_copilot.stages.stage1_dsl.mal_schema import MALModel

INFO_KINDS = ("user", "developer", "modeler")
ELEMENT_KINDS = ("assets", "attack_steps", "defenses", "associations", "categories")

_LINE_COMMENT = re.compile(r"//")
_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')


def _filled(meta: dict[str, Any] | None, kind: str) -> bool:
    value = (meta or {}).get(kind)
    return isinstance(value, str) and bool(value.strip())


def _count(elements: list[dict[str, Any]]) -> dict[str, int]:
    row = {"total": len(elements)}
    for kind in INFO_KINDS:
        row[kind] = sum(1 for e in elements if _filled(e.get("meta"), kind))
    row["any"] = sum(1 for e in elements if any(_filled(e.get("meta"), k) for k in INFO_KINDS))
    return row


def info_coverage(spec: dict[str, Any]) -> dict[str, dict[str, int]]:
    """``{element kind: {total, user, developer, modeler, any}}`` of a compiled language spec."""
    steps = [s for a in spec["assets"] for s in a["attackSteps"]]
    return {
        "assets": _count(spec["assets"]),
        "attack_steps": _count([s for s in steps if s["type"] != "defense"]),
        "defenses": _count([s for s in steps if s["type"] == "defense"]),
        "associations": _count(spec["associations"]),
        "categories": _count(spec.get("categories", [])),
    }


def comment_lines(source: str) -> int:
    """Number of source lines that hold (part of) a ``//`` or ``/* */`` comment; strings are ignored."""
    count = 0
    in_block = False
    for raw in source.splitlines():
        line = _STRING.sub('""', raw)
        has = in_block
        while line:
            if in_block:
                end = line.find("*/")
                if end < 0:
                    line = ""
                    break
                in_block, line = False, line[end + 2 :]
                continue
            start_block, start_line = line.find("/*"), line.find("//")
            if start_line >= 0 and (start_block < 0 or start_line < start_block):
                has = True
                break
            if start_block < 0:
                break
            has, in_block, line = True, True, line[start_block + 2 :]
        count += has
    return count


def language_comment_lines(main_file: Path) -> int:
    """Comment lines of a language and every ``.mal`` file next to or below its main file."""
    return sum(comment_lines(p.read_text(encoding="utf-8")) for p in sorted(main_file.parent.rglob("*.mal")))


def strip_documentation(model: MALModel) -> MALModel:
    """The language with every description of assets, steps, associations and categories emptied."""
    data = model.model_dump(mode="json")
    for category in data.get("categories", []):
        category["description"] = ""
        for asset in category.get("assets", []):
            asset["description"] = ""
            for step in asset.get("attack_steps", []):
                step["description"] = ""
    for assoc in data.get("associations", []):
        assoc["description"] = ""
    return MALModel.model_validate(data)
