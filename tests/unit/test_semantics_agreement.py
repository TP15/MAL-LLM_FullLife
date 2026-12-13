"""The stage-3 engine and the qualitative reachability decide reachability alike (D-059).

Both follow the MAL rules of mal-simulator: the engine calls them directly, the reachability analysis
(WP4b, D-027) states them as a fixpoint. With TTCs ignored, the set of steps the engine reaches must be
exactly the set the reachability analysis reaches - for the demo, the reference cases L1-L3 and a toy
language with a guarded AND step, an existence condition and a defense on an OR step.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mal_copilot.analysis.reachability import reach
from mal_copilot.analysis.semantics import StepGraph
from mal_copilot.stages.common.language import LanguageView
from mal_copilot.stages.stage2_instance.convert import from_toolbox_dict
from mal_copilot.stages.stage2_instance.models import InstanceSpec
from mal_copilot.stages.stage3_sim import engine
from mal_copilot.stages.stage3_sim.config_schema import SimulationConfig
from tests.conftest import DEMO
from tests.unit.test_stage3 import GUARDED

ROOT = Path(__file__).resolve().parents[2]
CASES = [DEMO / "expected", *(ROOT / "eval" / "cases" / c / "references" for c in ("L1", "L2", "L3"))]


def _engine_reached(graph: engine.Graph, entries: list[str], enabled: dict[str, bool]) -> set[str]:
    best, _ = engine._propagate(graph, entries, dict.fromkeys(graph.nodes, 0.0), enabled)
    return {f"{graph.nodes[k].asset_id}:{graph.nodes[k].step}" for k in best}


def _check(view: LanguageView, spec: InstanceSpec, config: SimulationConfig) -> None:
    graph = engine.build_graph(view, spec, config)
    steps = StepGraph.from_attack_graph(graph.toolbox)
    entries = [e.key for e in config.entry_points()]
    names = [f"{graph.nodes[k].asset_id}:{graph.nodes[k].step}" for k in entries]
    for enabled in (
        {},
        {k: v >= 0.5 for k, v in graph.model_defenses.items()},
        dict.fromkeys(graph.model_defenses, True),
    ):
        expected = set(
            reach(
                steps,
                names,
                {f"{k[5:].split('.', 1)[0]}:{k.split('.', 1)[1]}" for k, on in enabled.items() if on},
            ).depth
        )
        assert _engine_reached(graph, entries, enabled) == expected


@pytest.mark.parametrize("case", CASES, ids=lambda p: p.parent.name if p.name == "references" else "demo")
def test_engine_and_reachability_agree_on_cases(case: Path) -> None:
    view = LanguageView.from_source((case / "language.mal").read_text(encoding="utf-8"))
    spec = from_toolbox_dict(json.loads((case / "instance_model.json").read_text(encoding="utf-8")), view)
    config = SimulationConfig.model_validate_json((case / "sim_config.json").read_text(encoding="utf-8"))
    _check(view, spec, config)


def test_engine_and_reachability_agree_on_conditions() -> None:
    view = LanguageView.from_source(GUARDED)
    spec = InstanceSpec.model_validate(
        {
            "assets": [
                {
                    "id": "a1",
                    "name": "A1",
                    "type": "A",
                    "source_component": "c",
                    "defenses": [{"name": "guard", "enabled": True}],
                },
                {"id": "b1", "name": "B1", "type": "B", "source_component": "c"},
                {"id": "b2", "name": "B2", "type": "B", "source_component": "c"},
                {"id": "b3", "name": "B3", "type": "B", "source_component": "c"},
            ],
            "links": [{"source_id": "b1", "field": "peers", "target_id": "b2"}],
        }
    )
    config = SimulationConfig.model_validate(
        {
            "scenario_name": "conditions",
            "attackers": [
                {
                    "name": "att",
                    "entry_points": [
                        {"asset_id": "a1", "attack_step": "start"},
                        {"asset_id": "b1", "attack_step": "reach"},
                        {"asset_id": "b3", "attack_step": "reach"},
                    ],
                }
            ],
            "targets": [{"asset_id": "a1", "attack_step": "both"}],
            "monte_carlo": {"iterations": 1, "seed": 1, "time_horizon": 1e6},
        }
    )
    _check(view, spec, config)
