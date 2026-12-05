"""Build the offline fixtures of the evaluation cases (``eval/cases/<case>/fixtures``).

With the ``fake`` provider every experiment can run without network (NFR-7, definition of done). The
fixtures are derived deterministically from the reference material of each case:

* R  - the JSON model MAL-LLM generated in ER 2025, converted to the copilot schema (``generation``)
  and, unchanged, as the answer of the historical baseline (``eval_baseline``),
* T* - the MAL-LLM output of ER 2025, compiled and converted to the copilot schema.

Fake answers are a test device only: results of a fake experiment say nothing about any model.

Usage::

    uv run python eval/tools/build_fake_fixtures.py
"""

from __future__ import annotations

import json
from pathlib import Path

from mal_copilot.evaluation.baseline_legacy import MALModel as LegacyModel
from mal_copilot.evaluation.language import compiled_spec, langspec_to_model
from mal_copilot.stages.stage1_dsl.mal_schema import MALModel
from mal_copilot.stages.stage1_dsl.transpile import json_to_mal
from mal_copilot.validators.malc import MalcValidator

CASES = Path(__file__).resolve().parents[1] / "cases"


def rationale(elements: list[str]) -> dict:
    return {
        "decisions": [
            {
                "summary": "Assets follow the components named in the input.",
                "rationale": "Offline fixture: one decision so that the decision ledger is not empty.",
                "assumptions": [],
                "elements": elements[:2],
            }
        ],
        "open_questions": [],
    }


def legacy_to_model(data: dict) -> MALModel:
    """ER 2025 JSON -> copilot schema. Steps guarded by a defense become AND steps (MAL semantics);
    role names are put on the side MAL expects (ER 2025 wrote them inverted, see legacy_comparison.md)."""
    legacy = LegacyModel.model_validate(data, by_name=True)
    guarded = {
        (a.asset_name, t.target_attack_step_name)
        for a in legacy.asset_definitions
        for d in a.defenses or []
        for t in d.reaches_if_false or []
        if not t.target_asset_role
    }
    categories: dict[str, list[dict]] = {}
    for a in legacy.asset_definitions:
        steps = []
        for s in a.attack_steps or []:
            kind = (
                "and"
                if s.attackstep_type in ("&", "AND") or (a.asset_name, s.attackstep_name) in guarded
                else "or"
            )
            ttc = s.ttc_distribution
            steps.append(
                {
                    "name": s.attackstep_name,
                    "step_type": kind,
                    "description": s.attackstep_name,
                    "ttc": {"distribution": "Exponential", "parameters": [ttc.lambda_]}
                    if ttc is not None and ttc.lambda_ is not None
                    else None,
                    "reaches": [
                        f"{r.target_asset_role}.{r.target_attack_step_name}"
                        if r.target_asset_role
                        else r.target_attack_step_name
                        for r in s.reaches or []
                    ],
                }
            )
        for d in a.defenses or []:
            steps.append(
                {
                    "name": d.defense_name,
                    "step_type": "defense",
                    "description": d.defense_name,
                    "ttc": None,
                    "reaches": [
                        f"{r.target_asset_role}.{r.target_attack_step_name}"
                        if r.target_asset_role
                        else r.target_attack_step_name
                        for r in d.reaches_if_false or []
                    ],
                }
            )
        categories.setdefault(a.category, []).append(
            {"name": a.asset_name, "description": a.asset_name, "is_abstract": a.is_abstract,
             "extends": a.extends, "attack_steps": steps}
        )  # fmt: skip
    mult = {"*": "*", "1": "1", "0..1": "0..1", "1..*": "1..*"}
    return MALModel.model_validate(
        {
            "language_id": legacy.meta.language_name,
            "version": legacy.meta.language_version,
            "categories": [{"name": n, "description": n, "assets": a} for n, a in categories.items()],
            "associations": [
                {
                    "name": x.association_name,
                    "description": x.association_name,
                    "left_asset": x.end1_asset_type,
                    "left_field": x.end2_role_name,
                    "left_multiplicity": mult.get(x.end1_multiplicity, "*"),
                    "right_asset": x.end2_asset_type,
                    "right_field": x.end1_role_name,
                    "right_multiplicity": mult.get(x.end2_multiplicity, "*"),
                }
                for x in legacy.association_definitions
            ],
        }
    )


def write(folder: Path, model: MALModel) -> None:
    result = MalcValidator(None).validate(json_to_mal(model))
    if not result.passed:
        raise SystemExit(
            f"{folder}: fixture language does not compile: {[d.render() for d in result.diagnostics]}"
        )
    (folder / "dsl" / "generation").mkdir(parents=True, exist_ok=True)
    (folder / "dsl" / "rationale").mkdir(parents=True, exist_ok=True)
    (folder / "dsl" / "generation" / "1.json").write_text(model.model_dump_json(indent=1) + "\n")
    names = [a.name for c in model.categories for a in c.assets]
    (folder / "dsl" / "rationale" / "1.json").write_text(json.dumps(rationale(names), indent=1) + "\n")


def main() -> None:
    legacy = json.loads((CASES / "R" / "references" / "mal_llm.json").read_text(encoding="utf-8"))
    fixtures = CASES / "R" / "fixtures"
    write(fixtures, legacy_to_model(legacy))
    answer = LegacyModel.model_validate(legacy, by_name=True).model_dump_json(by_alias=True, indent=1)
    (fixtures / "dsl" / "eval_baseline").mkdir(parents=True, exist_ok=True)
    (fixtures / "dsl" / "eval_baseline" / "1.json").write_text(answer + "\n", encoding="utf-8")
    for case in ("T1", "T2", "T3", "T4", "T5"):
        spec = compiled_spec((CASES / case / "references" / "mal_llm_er2025.mal").read_text(encoding="utf-8"))
        if spec is None:
            raise SystemExit(f"{case}: the ER 2025 output does not compile")
        write(CASES / case / "fixtures", langspec_to_model(spec))


if __name__ == "__main__":
    main()
