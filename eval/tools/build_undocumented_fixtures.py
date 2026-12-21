"""Offline answers for opening a reference language without its documentation (B-DOC, D-085).

With every ``user info`` removed, the approval of stage 1 asks the cheap model for a glossary of all elements
(D-019). With the ``fake`` provider these files answer that call and the StageDigest call:
``eval/fixtures/reference_run_undocumented/<case>/dsl/{glossary,digest}/1.json``. B-DOC-OVR approves stage 1
again after the gate override, in the unit's run with the case's fixtures, so the same glossary answer is also
written to ``eval/cases/<case>/fixtures/dsl/glossary/1.json`` (never asked for with the documented language).
The definitions are placeholders that say so; they are a test device and say nothing about any model.

Usage::

    uv run python eval/tools/build_undocumented_fixtures.py            # write
    uv run python eval/tools/build_undocumented_fixtures.py --check    # compare with the stored files
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from mal_copilot.evaluation.cases import CaseRegistry
from mal_copilot.evaluation.documentation import strip_documentation
from mal_copilot.evaluation.language import compiled_spec, langspec_to_model
from mal_copilot.stages.stage1_dsl.elements import described_elements

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / "eval"
OUT = EVAL / "fixtures" / "reference_run_undocumented"
CASES = ("L1", "L2", "L3")


def files() -> dict[Path, str]:
    registry = CaseRegistry(EVAL / "cases")
    digest = (EVAL / "fixtures" / "reference_run" / "dsl" / "digest" / "1.json").read_text(encoding="utf-8")
    out: dict[Path, str] = {OUT / "README.md": (EVAL / "tools" / "README_undocumented.md").read_text("utf-8")}
    for case_id in CASES:
        case = registry.get(case_id)
        spec = compiled_spec(case.reference_text("reference_language"))
        assert spec is not None, case_id
        model = strip_documentation(langspec_to_model(spec))
        elements = sorted(described_elements(model))
        glossary = {
            "definitions": [
                {"element": e, "definition": f"Offline placeholder definition of {e} (fake provider)."}
                for e in elements
            ]
        }
        text = json.dumps(glossary, indent=1) + "\n"
        out[OUT / case_id / "dsl" / "glossary" / "1.json"] = text
        out[Path(case.fixtures_dir()) / "dsl" / "glossary" / "1.json"] = text
        out[OUT / case_id / "dsl" / "digest" / "1.json"] = digest
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    wanted = files()
    if args.check:
        bad = [
            str(p.relative_to(ROOT)) for p, t in wanted.items() if not p.exists() or p.read_text("utf-8") != t
        ]
        print("identical" if not bad else "DIFFERENT: " + ", ".join(bad))
        return 1 if bad else 0
    if OUT.exists():
        shutil.rmtree(OUT)
    for path, text in wanted.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    print(f"wrote {len(wanted)} fixture files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
