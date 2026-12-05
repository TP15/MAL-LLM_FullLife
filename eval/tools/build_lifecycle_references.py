"""Build and check the reference artefacts of the lifecycle cases (``eval/cases/L*/references``).

The hand-written sources of a case are ``language.mal``, ``instance_spec.json`` (stage-2 copilot schema)
and ``sim_config.json``. This tool validates them with the same deterministic validators that guard the
gates (stage-1 validator, conformance checker, sim-config validator), writes ``instance_model.json``
(mal-toolbox format, as the stage-2 copilot stores it) and computes ``metrics.json`` with the simulation
job. Numbers in the references therefore come from code, never from prose.

Cases without ``instance_spec.json`` (L1, whose references are the reviewed demo outputs) are only
checked: the stored instance model must pass conformance and the metrics must be reproduced
byte-identically.

Usage::

    uv run python eval/tools/build_lifecycle_references.py L2 L3       # build
    uv run python eval/tools/build_lifecycle_references.py --check L1 L2 L3
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from mal_copilot.config import get_settings
from mal_copilot.stages.common.language import LanguageView
from mal_copilot.stages.stage2_instance.convert import from_toolbox_dict, to_toolbox_json
from mal_copilot.stages.stage2_instance.models import InstanceSpec
from mal_copilot.stages.stage3_sim.config_schema import SimulationConfig
from mal_copilot.stages.stage3_sim.job import execute
from mal_copilot.validators.conformance import ConformanceChecker
from mal_copilot.validators.malc import MalcValidator
from mal_copilot.validators.sim_config import SimConfigValidator

CASES = Path(__file__).resolve().parents[1] / "cases"


def _errors(diagnostics: list) -> list[str]:
    return [f"{d.code}: {d.message}" for d in diagnostics if d.severity.value == "error"]


def build(case_id: str, check_only: bool) -> list[str]:
    settings = get_settings()
    ref = CASES / case_id / "references"
    source = (ref / "language.mal").read_text(encoding="utf-8")
    language = MalcValidator(settings.malc_path).validate(source)
    problems = [f"language: {e}" for e in _errors(language.diagnostics)]
    if problems:
        return problems
    view = LanguageView.from_source(source)

    spec_path = ref / "instance_spec.json"
    if spec_path.exists():
        spec = InstanceSpec.model_validate_json(spec_path.read_text(encoding="utf-8"))
        instance_json = to_toolbox_json(spec, view, name=case_id)
    else:
        instance_json = (ref / "instance_model.json").read_text(encoding="utf-8")
        spec = from_toolbox_dict(json.loads(instance_json), view)
    problems += [f"instance: {e}" for e in _errors(ConformanceChecker(view).check(spec))]

    config_json = (ref / "sim_config.json").read_text(encoding="utf-8")
    config = SimulationConfig.model_validate_json(config_json)
    validator = SimConfigValidator(view, spec, settings.sim_max_iterations, settings.sim_max_horizon)
    problems += [f"sim_config: {e}" for e in _errors(validator.check(config))]
    if problems:
        return problems

    _, metrics = execute(source, instance_json, config_json)
    metrics_json = json.dumps(metrics, sort_keys=True)
    if check_only or not spec_path.exists():
        if spec_path.exists() and (ref / "instance_model.json").read_text(encoding="utf-8") != instance_json:
            problems.append("instance_model.json is stale (rebuild)")
        if (ref / "metrics.json").read_text(encoding="utf-8").strip() != metrics_json:
            problems.append("metrics.json is not reproduced (rebuild or review the engine change)")
        return problems
    (ref / "instance_model.json").write_text(instance_json, encoding="utf-8")
    (ref / "metrics.json").write_text(metrics_json, encoding="utf-8")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cases", nargs="+")
    parser.add_argument("--check", action="store_true", help="validate and compare, write nothing")
    args = parser.parse_args(argv)
    failed = False
    for case_id in args.cases:
        problems = build(case_id, args.check)
        print(f"{case_id}: {'ok' if not problems else 'FAILED'}")
        for p in problems:
            print(f"  - {p}")
        failed |= bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
