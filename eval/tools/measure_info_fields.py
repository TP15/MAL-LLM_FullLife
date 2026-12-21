"""Descriptive measurement: how many elements of a MAL language carry their own documentation (D-085).

For each language the share of assets, attack steps, defenses and associations with a non-empty
``user info``, ``developer info`` or ``modeler info`` is counted from the compiled language (mal-toolbox
``meta``), plus the comment lines of its source files. Purely deterministic; no model is involved.

Languages:

* the public MAL languages of the mal-lang organisation, pinned to a commit (cloned with ``git``). A language
  that includes coreLang is compiled with the coreLang version of its ``pom.xml``; only its **own** elements
  (assets, steps and associations that the coreLang dependency does not define) are counted, the totals with
  the dependency are given as well;
* the languages in this repository: the reference languages of L1-L3 and the MAL-LLM outputs of ER 2025
  (T1-T5). The ``enterpriselang.mal`` of the T cases is an excerpt of the ER 2025 study, not the public
  language, and does not compile on its own; the public enterpriseLang is measured instead.

Usage::

    uv run python eval/tools/measure_info_fields.py            # writes eval/measurements/info_fields.json
    uv run python eval/tools/measure_info_fields.py --check    # recomputes and compares with the stored file
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mal_copilot.evaluation.documentation import (
    ELEMENT_KINDS,
    INFO_KINDS,
    info_coverage,
    language_comment_lines,
)
from mal_copilot.validators.maltoolbox_env import maltoolbox_modules

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "eval" / "measurements" / "info_fields.json"
COUNTED = ("assets", "attack_steps", "defenses", "associations")


@dataclass(frozen=True)
class Public:
    name: str
    commit: str
    main: str  # main file below the repository root
    core: str | None = None  # commit of the coreLang dependency (pom.xml), if the language includes it


CORELANG = "https://github.com/mal-lang/coreLang"
PUBLIC = [
    Public("coreLang", "63df37bc8105945e3e5d024d3871052613d8f4a6", "src/main/mal/main.mal"),
    Public("enterpriseLang", "f49c114f8a05cc72b5eb3f0f81b1e70dc01cee3a", "src/main/mal/enterpriselang.mal"),
    # pom.xml: corelang 0.8.0 (tag v0.8.0)
    Public(
        "vehicleLang",
        "1eff11ea7b171b76e9d101b79465e13454d613ef",
        "src/main/mal/main.mal",
        core="v0.8.0",
    ),
    # pom.xml: corelang 1.0.0 (tag v1.0.0)
    Public("icsLang", "4f73086b1ca30212817763a017af0392f29abccc", "src/main/mal/main.mal", core="v1.0.0"),
    Public("tyrLang", "439091ccda73c6c43e3e0a5a4783fa2df93cf59a", "src/main/mal/main.mal"),
    Public("exampleLang", "3c773b42af67b39c6962245bb05e46ccb5e8b153", "src/main/mal/exampleLang.mal"),
]

LOCAL = {
    **{f"reference {c}": f"eval/cases/{c}/references/language.mal" for c in ("L1", "L2", "L3")},
    **{
        f"MAL-LLM ER 2025 {t}": f"eval/cases/{t}/references/mal_llm_er2025.mal"
        for t in ("T1", "T2", "T3", "T4", "T5")
    },
}


def _git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _checkout(url: str, ref: str, dest: Path) -> str:
    _git("clone", "--quiet", url, str(dest))
    _git("checkout", "--quiet", ref, cwd=dest)
    return _git("rev-parse", "HEAD", cwd=dest)


def _compile(main: Path) -> dict[str, Any]:
    spec: dict[str, Any] = maltoolbox_modules().MalCompiler().compile(str(main))
    return spec


def _sha256_tree(mal_dir: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(mal_dir.rglob("*.mal")):
        digest.update(str(path.relative_to(mal_dir)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _own(spec: dict[str, Any], core: dict[str, Any]) -> dict[str, Any]:
    """The elements of ``spec`` that the dependency ``core`` does not define."""
    core_assets = {a["name"]: {s["name"] for s in a["attackSteps"]} for a in core["assets"]}
    assets = []
    for asset in spec["assets"]:
        known = core_assets.get(asset["name"])
        steps = [s for s in asset["attackSteps"] if known is None or s["name"] not in known]
        if known is None:
            assets.append({**asset, "attackSteps": steps})
        else:  # a coreLang asset: not counted itself, but steps added to it are
            assets.append({**asset, "attackSteps": steps, "_inherited": True})

    def key(a: dict[str, Any]) -> tuple[str, str, str, str]:
        return (a["leftAsset"], a["leftField"], a["rightAsset"], a["rightField"])

    core_assocs = {key(a) for a in core["associations"]}
    cov = info_coverage(
        {
            "assets": [a for a in assets if not a.get("_inherited")],
            "associations": [a for a in spec["associations"] if key(a) not in core_assocs],
            "categories": [],
        }
    )
    # attack steps and defenses added to inherited coreLang assets count as own steps
    extra = info_coverage({"assets": [a for a in assets if a.get("_inherited")], "associations": []})
    for kind in ("attack_steps", "defenses"):
        for col in cov[kind]:
            cov[kind][col] += extra[kind][col]
    return cov


def measure_public(work: Path) -> list[dict[str, Any]]:
    rows = []
    for lang in PUBLIC:
        repo = work / lang.name
        commit = _checkout(f"https://github.com/mal-lang/{lang.name}", lang.commit, repo)
        mal_dir = repo / "src" / "main" / "mal"
        row: dict[str, Any] = {"language": lang.name, "source": f"github.com/mal-lang/{lang.name}@{commit}"}
        comments = language_comment_lines(repo / lang.main)
        sha = _sha256_tree(mal_dir)
        if lang.core:
            core_repo = work / f"coreLang-{lang.core}"
            core_commit = _checkout(CORELANG, lang.core, core_repo)
            core_dir = core_repo / "src" / "main" / "mal"
            shutil.copytree(core_dir, mal_dir / "org.mal-lang.coreLang")
            core_spec = _compile(core_dir / "main.mal")
            spec = _compile(repo / lang.main)
            row["dependency"] = f"coreLang {lang.core} ({core_commit})"
            row["coverage"] = _own(spec, core_spec)
            row["coverage_with_dependency"] = info_coverage(spec)
        else:
            row["coverage"] = info_coverage(_compile(repo / lang.main))
        row["comment_lines"] = comments
        row["sha256_mal_files"] = sha
        rows.append(row)
    return rows


def measure_local() -> list[dict[str, Any]]:
    rows = []
    for name, rel in LOCAL.items():
        path = ROOT / rel
        source = path.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            main = Path(tmp) / "language.mal"
            main.write_text(source, encoding="utf-8")
            try:
                cov = info_coverage(_compile(main))
            except Exception as exc:  # e.g. an ER 2025 output that does not compile
                rows.append({"language": name, "source": rel, "error": f"{type(exc).__name__}: {exc}"[:300]})
                continue
            comments = language_comment_lines(main)
        rows.append(
            {
                "language": name,
                "source": rel,
                "coverage": cov,
                "comment_lines": comments,
                "sha256_mal_files": hashlib.sha256(source.encode()).hexdigest(),
            }
        )
    return rows


def _pct(n: int, total: int) -> str:
    return "–" if total == 0 else f"{100 * n / total:.0f} % ({n}/{total})"


def markdown(doc: dict[str, Any]) -> str:
    lines = [
        "| Language | Assets with user info | Attack steps with user info | Defenses with user info | "
        "Associations with user info | Steps with any info | Comment lines |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in doc["languages"]:
        if "error" in row:
            lines.append(f"| {row['language']} | does not compile | | | | | |")
            continue
        c = row["coverage"]
        steps_any = c["attack_steps"]["any"] + c["defenses"]["any"]
        steps_total = c["attack_steps"]["total"] + c["defenses"]["total"]
        lines.append(
            f"| {row['language']} | {_pct(c['assets']['user'], c['assets']['total'])} | "
            f"{_pct(c['attack_steps']['user'], c['attack_steps']['total'])} | "
            f"{_pct(c['defenses']['user'], c['defenses']['total'])} | "
            f"{_pct(c['associations']['user'], c['associations']['total'])} | "
            f"{_pct(steps_any, steps_total)} | {row['comment_lines']} |"
        )
    return "\n".join(lines)


def measure() -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        public = measure_public(Path(tmp))
    return {
        "description": "Elements with a non-empty info field per MAL language (D-085); "
        "eval/tools/measure_info_fields.py",
        "info_kinds": list(INFO_KINDS),
        "element_kinds": list(ELEMENT_KINDS),
        "counted": list(COUNTED),
        "languages": public + measure_local(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="compare with the stored measurement")
    parser.add_argument("--markdown", action="store_true", help="print the table of the stored measurement")
    args = parser.parse_args()
    if args.markdown:
        print(markdown(json.loads(OUT.read_text(encoding="utf-8"))))
        return 0
    doc = measure()
    text = json.dumps(doc, indent=2, sort_keys=True) + "\n"
    if args.check:
        same = OUT.exists() and OUT.read_text(encoding="utf-8") == text
        print("identical" if same else "DIFFERENT from the stored measurement")
        return 0 if same else 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(markdown(doc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
