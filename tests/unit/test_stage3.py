"""WP5: simulation config, validator, engine, metrics, linking and report."""

from __future__ import annotations

import json
import math
import random

import pytest

from mal_copilot.lco.models import DecisionDraft, LifecycleContext, StageId, StageStatus, UserIntent, utcnow
from mal_copilot.stages.common.language import LanguageView
from mal_copilot.stages.stage1_dsl.mal_schema import MALModel
from mal_copilot.stages.stage1_dsl.transpile import json_to_mal
from mal_copilot.stages.stage2_instance.models import InstanceSpec
from mal_copilot.stages.stage3_sim import engine
from mal_copilot.stages.stage3_sim.config_schema import SimulationConfig, build_config_schema
from mal_copilot.stages.stage3_sim.linking import link_findings, path_elements
from mal_copilot.stages.stage3_sim.metrics import aggregate, format_metric
from mal_copilot.stages.stage3_sim.report import AnalystReport, ReportValidator
from mal_copilot.storage.local import MemoryDocumentStore
from mal_copilot.storage.repository import LCORepository
from mal_copilot.validators.sim_config import SimConfigValidator
from tests.conftest import DEMO

TOY = """#id: "org.test.toy"
#version: "1.0.0"
category T {
  asset A {
    | start -> step1, x
    | step1 [Exponential(1.0)] -> step2
    | step2 [Exponential(0.5)]
    | x [Exponential(2.0)] -> both
    | y [Exponential(2.0)] -> both
    & both
    # guard -> step1
  }
}
associations {
}
"""


@pytest.fixture(scope="module")
def toy() -> tuple[LanguageView, InstanceSpec]:
    view = LanguageView.from_source(TOY)
    return view, InstanceSpec(
        assets=[{"id": "a1", "name": "A1", "type": "A", "source_component": "c"}], links=[]
    )


def toy_config(**mc) -> SimulationConfig:  # type: ignore[no-untyped-def]
    return SimulationConfig.model_validate(
        {
            "scenario_name": "toy",
            "attackers": [{"name": "att", "entry_points": [{"asset_id": "a1", "attack_step": "start"}]}],
            "targets": [
                {"asset_id": "a1", "attack_step": "step2"},
                {"asset_id": "a1", "attack_step": "both"},
            ],
            "variants": [
                {
                    "name": "guarded",
                    "description": "guard on",
                    "defense_states": [{"asset_id": "a1", "defense": "guard", "enabled": True}],
                }
            ],
            "monte_carlo": {"iterations": 20000, "seed": 1, "time_horizon": 1e6, **mc},
        }
    )


# ---- engine ---------------------------------------------------------------------------------


def test_chain_of_exponentials_matches_analytic_mean(toy) -> None:
    view, spec = toy
    raw = engine.run(view, spec, toy_config())
    times = [it.times["inst:a1.step2"] for it in raw.iterations]
    assert abs(sum(times) / len(times) - 3.0) < 0.1  # E[Exp(1)] + E[Exp(0.5)] = 1 + 2


def test_and_step_needs_all_parents(toy) -> None:
    view, spec = toy
    raw = engine.run(view, spec, toy_config(iterations=200))
    # 'y' has no parent reachable from the entry point, so the AND step 'both' is never reached.
    assert all(math.isinf(it.times["inst:a1.both"]) for it in raw.iterations)


def test_enabled_defense_does_not_block_an_or_step(toy) -> None:
    """MAL semantics as in mal-simulator (D-059): a defense never blocks an OR step with an attack parent."""
    view, spec = toy
    raw = engine.run(view, spec, toy_config(iterations=50), variant="guarded")
    assert all(not math.isinf(it.times["inst:a1.step2"]) for it in raw.iterations)


GUARDED = """#id: "org.test.guarded"
#version: "1.0.0"
category T {
  asset A {
    | start -> a, b
    | a [Exponential(1.0)] -> both
    | b [Exponential(1.0)] -> both
    & both
    # guard -> both
  }
  asset B {
    | reach -> needsPeer
    & needsPeer
    E peerExists <- peers -> needsPeer
  }
}
associations {
  B [owner] * <-- Peering --> * [peers] B
}
"""


def _guarded_config(
    entry: tuple[str, str], target: tuple[str, str], defenses: list | None = None
) -> SimulationConfig:
    return SimulationConfig.model_validate(
        {
            "scenario_name": "guarded",
            "attackers": [{"name": "att", "entry_points": [{"asset_id": entry[0], "attack_step": entry[1]}]}],
            "targets": [{"asset_id": target[0], "attack_step": target[1]}],
            "defense_states": defenses or [],
            "monte_carlo": {"iterations": 20, "seed": 1, "time_horizon": 1e6},
        }
    )


def test_enabled_defense_blocks_an_and_step() -> None:
    view = LanguageView.from_source(GUARDED)
    spec = InstanceSpec(assets=[{"id": "a1", "name": "A1", "type": "A", "source_component": "c"}], links=[])
    open_ = engine.run(view, spec, _guarded_config(("a1", "start"), ("a1", "both")))
    assert all(not math.isinf(it.times["inst:a1.both"]) for it in open_.iterations)
    guarded = engine.run(
        view,
        spec,
        _guarded_config(
            ("a1", "start"), ("a1", "both"), [{"asset_id": "a1", "defense": "guard", "enabled": True}]
        ),
    )
    assert all(math.isinf(it.times["inst:a1.both"]) for it in guarded.iterations)


def test_existence_condition_follows_the_model() -> None:
    """``E`` is a condition, not an attack step: met -> not necessary, unmet -> blocks (mal-simulator)."""
    view = LanguageView.from_source(GUARDED)
    alone = InstanceSpec(assets=[{"id": "b1", "name": "B1", "type": "B", "source_component": "c"}], links=[])
    raw = engine.run(view, alone, _guarded_config(("b1", "reach"), ("b1", "needsPeer")))
    assert all(math.isinf(it.times["inst:b1.needsPeer"]) for it in raw.iterations)
    pair = InstanceSpec.model_validate(
        {
            "assets": [
                {"id": "b1", "name": "B1", "type": "B", "source_component": "c"},
                {"id": "b2", "name": "B2", "type": "B", "source_component": "c"},
            ],
            "links": [{"source_id": "b1", "field": "peers", "target_id": "b2"}],
        }
    )
    raw = engine.run(view, pair, _guarded_config(("b1", "reach"), ("b1", "needsPeer")))
    assert all(it.times["inst:b1.needsPeer"] == 0.0 for it in raw.iterations)


def test_seeded_runs_are_reproducible(toy) -> None:
    view, spec = toy
    first = engine.run(view, spec, toy_config(iterations=100))
    second = engine.run(view, spec, toy_config(iterations=100))
    other = engine.run(view, spec, toy_config(iterations=100, seed=2))
    assert [i.times for i in first.iterations] == [i.times for i in second.iterations]
    assert [i.times for i in first.iterations] != [i.times for i in other.iterations]


def test_common_random_numbers_across_variants() -> None:
    """Variants differ only where their defenses act: unaffected targets have identical samples."""
    view = LanguageView.from_source((DEMO / "expected/language.mal").read_text())
    from mal_copilot.stages.stage2_instance.convert import from_toolbox_dict

    spec = from_toolbox_dict(json.loads((DEMO / "expected/instance_model.json").read_text()), view)
    config = SimulationConfig.model_validate_json((DEMO / "expected/sim_config.json").read_text())
    config.targets.append(
        config.targets[0].model_copy(update={"asset_id": "alice", "attack_step": "clickLink"})
    )
    config.monte_carlo.iterations = 200
    results = engine.run_all(view, spec, config)
    clicks = {v: [it.times["inst:alice.clickLink"] for it in r.iterations] for v, r in results.items()}
    assert clicks["baseline"] == clicks["mfa_everywhere"] == clicks["patched_db_server"]


@pytest.mark.parametrize(
    ("expr", "expected_mean"),
    [
        ({"type": "function", "name": "Exponential", "arguments": [0.25]}, 4.0),
        ({"type": "function", "name": "Uniform", "arguments": [2.0, 4.0]}, 3.0),
        ({"type": "function", "name": "Gamma", "arguments": [2.0, 1.5]}, 3.0),
        (
            {
                "type": "addition",
                "lhs": {"type": "number", "value": 1.0},
                "rhs": {"type": "function", "name": "Exponential", "arguments": [1.0]},
            },
            2.0,
        ),
    ],
)
def test_distribution_sampling(expr, expected_mean) -> None:
    rng = random.Random(0)
    values = [engine.sample(expr, rng) for _ in range(20000)]
    assert abs(sum(values) / len(values) - expected_mean) < 0.1


def test_bernoulli_product_is_a_feasibility_gate() -> None:
    rng = random.Random(0)
    values = [
        engine.sample({"type": "function", "name": "HardAndUncertain", "arguments": []}, rng)
        for _ in range(4000)
    ]
    feasible = [v for v in values if not math.isinf(v)]
    assert abs(len(feasible) / len(values) - 0.5) < 0.05 and abs(sum(feasible) / len(feasible) - 10) < 1.0


# ---- metrics --------------------------------------------------------------------------------


def test_metrics_aggregate_and_delta(toy) -> None:
    view, spec = toy
    config = toy_config(iterations=1000, time_horizon=3.0)
    metrics = aggregate(engine.run_all(view, spec, config), horizon=3.0)
    flat = metrics["flat"]
    p = flat["baseline.inst:a1.step2.p_success"]
    analytic = 1 - 2 * math.exp(-1.5) + math.exp(-3)  # P(Exp(1) + Exp(0.5) <= 3)
    assert abs(p - analytic) < 0.04
    # the guard sits on an OR step with an attack parent: it does not block it (D-059), so nothing changes
    assert flat["guarded.inst:a1.step2.p_success"] == p
    assert flat["guarded.inst:a1.step2.delta_p_success"] == 0.0
    assert (
        flat["baseline.inst:a1.step2.ttc_p10"]
        <= flat["baseline.inst:a1.step2.ttc_median"]
        <= flat["baseline.inst:a1.step2.ttc_p90"]
    )
    assert metrics["variants"]["baseline"]["inst:a1.step2"]["top_paths"][0]["path"] == [
        "inst:a1.start",
        "inst:a1.step1",
        "inst:a1.step2",
    ]


def test_metrics_golden_for_demo() -> None:
    from mal_copilot.stages.stage3_sim.job import execute

    _, metrics = execute(
        (DEMO / "expected/language.mal").read_text(),
        (DEMO / "expected/instance_model.json").read_text(),
        (DEMO / "expected/sim_config.json").read_text(),
    )
    assert metrics == json.loads((DEMO / "expected/metrics.json").read_text())


def test_trace_reproduces_the_iteration_of_the_engine(demo) -> None:
    view, spec, config = demo
    raw = engine.run(view, spec, config, "baseline")
    for i in (0, 7):
        tr = engine.trace(view, spec, config, "baseline", i)
        times = {s["step"]: s["time"] for s in tr["combined"]["steps"]}
        for target, t in raw.iterations[i].times.items():
            if t <= config.monte_carlo.time_horizon:
                assert times[target] == pytest.approx(t, abs=1e-5)
            else:
                assert target not in times
        steps = [s["time"] for s in tr["combined"]["steps"]]
        assert steps == sorted(steps)
        assert all(s["time"] == 0 for s in tr["combined"]["steps"] if s["via"] is None)


def test_trace_per_attacker_uses_only_its_entry_points(toy) -> None:
    view, spec = toy
    data = toy_config(iterations=5).model_dump(mode="json")
    data["attackers"].append({"name": "idle", "entry_points": [{"asset_id": "a1", "attack_step": "step2"}]})
    config = SimulationConfig.model_validate(data)
    tr = engine.trace(view, spec, config, "baseline", 0)
    by_name = {a["name"]: a for a in tr["attackers"]}
    assert by_name["idle"]["entry_points"] == ["inst:a1.step2"]
    assert "inst:a1.start" not in {s["step"] for s in by_name["idle"]["steps"]}
    assert "inst:a1.start" in {s["step"] for s in by_name["att"]["steps"]}
    with pytest.raises(ValueError):
        engine.trace(view, spec, config, "nope", 0)
    with pytest.raises(ValueError):
        engine.trace(view, spec, config, "baseline", 5)


def test_format_metric() -> None:
    assert format_metric("x.p_success", 0.5) == "50.0 %"
    assert format_metric("x.delta_p_success", -0.25) == "-25.0 percentage points"
    assert format_metric("x.ttc_mean", None) == "n/a"


# ---- config schema & validator ----------------------------------------------------------------


@pytest.fixture(scope="module")
def demo() -> tuple[LanguageView, InstanceSpec, SimulationConfig]:
    from mal_copilot.stages.stage2_instance.convert import from_toolbox_dict

    language = json.loads((DEMO / "fixtures/dsl/generation/1.json").read_text())
    view = LanguageView.from_source(json_to_mal(MALModel.model_validate(language)))
    spec = from_toolbox_dict(json.loads((DEMO / "expected/instance_model.json").read_text()), view)
    config = SimulationConfig.model_validate_json((DEMO / "expected/sim_config.json").read_text())
    return view, spec, config


def test_config_schema_literals_match_instance(demo) -> None:
    import typing

    view, spec, _ = demo
    schema = build_config_schema(view, spec)
    target = typing.get_args(schema.model_fields["targets"].annotation)[0]
    assert set(typing.get_args(target.model_fields["asset_id"].annotation)) == {a.id for a in spec.assets}


def validate(demo, change) -> set[str]:  # type: ignore[no-untyped-def]
    view, spec, config = demo
    data = config.model_dump(mode="json")
    change(data)
    validator = SimConfigValidator(view, spec, max_iterations=10000, max_horizon=1000)
    return {d.code for d in validator.check(SimulationConfig.model_validate(data))}


SIM_CASES = {
    "SIM_NO_ATTACKER": lambda d: d.update(attackers=[]),
    "SIM_NO_TARGET": lambda d: d.update(targets=[]),
    "SIM_UNKNOWN_ASSET": lambda d: d["targets"].append({"asset_id": "ghost", "attack_step": "read"}),
    "SIM_UNKNOWN_STEP": lambda d: d["targets"].append({"asset_id": "customer-db", "attack_step": "login"}),
    "SIM_UNKNOWN_DEFENSE": lambda d: d["defense_states"].append(
        {"asset_id": "alice", "defense": "mfa", "enabled": True}
    ),
    "SIM_UNKNOWN_TYPE": lambda d: d["ttc_overrides"].append(
        {
            "asset_type": "Router",
            "attack_step": "x",
            "distribution": {"distribution": "Zero", "parameters": []},
        }
    ),
    "SIM_OVERRIDE_TARGET": lambda d: d["ttc_overrides"].append(
        {"attack_step": "use", "distribution": {"distribution": "Zero", "parameters": []}}
    ),
    "SIM_INVALID_DISTRIBUTION": lambda d: d["ttc_overrides"].append(
        {
            "asset_id": "alice",
            "attack_step": "clickLink",
            "distribution": {"distribution": "Exponential", "parameters": [-1]},
        }
    ),
    "SIM_ITERATIONS_BOUNDS": lambda d: d["monte_carlo"].update(iterations=0),
    "SIM_HORIZON_BOUNDS": lambda d: d["monte_carlo"].update(time_horizon=5000),
    "SIM_DUPLICATE_VARIANT": lambda d: d["variants"].append(dict(d["variants"][0])),
    "SIM_TARGET_UNREACHABLE": lambda d: d.update(
        attackers=[{"name": "x", "entry_points": [{"asset_id": "customer-db", "attack_step": "exfiltrate"}]}],
        targets=[{"asset_id": "alice", "attack_step": "clickLink"}],
    ),
    "SIM_ENTRY_IS_TARGET": lambda d: d["targets"].append(
        {"asset_id": "alice", "attack_step": "receivePhishing"}
    ),
}


def test_valid_demo_config(demo) -> None:
    assert validate(demo, lambda d: None) == set()


@pytest.mark.parametrize("code", sorted(SIM_CASES))
def test_each_sim_config_code(demo, code) -> None:
    assert code in validate(demo, SIM_CASES[code])


# ---- linking & report -------------------------------------------------------------------------


def lco_with(decisions: list[tuple[str, list[str], bool]]) -> LifecycleContext:
    repo = LCORepository(MemoryDocumentStore())
    run_id = repo.create_run(UserIntent(text="t", created_at=utcnow()))
    for stage, elements, invalid in decisions:
        d = repo.add_decision(
            run_id,
            DecisionDraft(
                stage=StageId(stage),
                summary="s",
                rationale="r",
                affected_elements=elements,
                origin="copilot_proposed",
            ),
        )
        if invalid:
            repo.invalidate_decisions(run_id, [d.decision_id], "G-001", "r")
    repo.set_stage_status(run_id, StageId.DSL, StageStatus.APPROVED)
    return repo.get_run(run_id)


PATH = [
    "inst:alice.receivePhishing",
    "inst:alice.clickLink",
    "inst:cred-alice.steal",
    "inst:cred-alice.use",
    "inst:laptop-alice.authenticate",
]


def test_path_elements_include_associations_and_declaring_steps(demo) -> None:
    view, spec, _ = demo
    elements = path_elements(PATH, view, spec)
    assert {
        "assoc:Ownership",
        "assoc:CredentialAccess",
        "Machine.authenticate",
        "User.clickLink",
        "inst:cred-alice",
        "Workstation",
    } <= elements


def test_linking_skips_invalidated_and_unrelated_decisions(demo) -> None:
    view, spec, _ = demo
    lco = lco_with(
        [
            ("dsl", ["assoc:Ownership"], False),
            ("dsl", ["User.clickLink"], True),
            ("dsl", ["Data.read"], False),
        ]
    )
    metrics = {"variants": {"baseline": {"t": {"top_paths": [{"path": PATH, "frequency": 1.0}]}}}}
    assert link_findings(lco, metrics, view, spec)["t"]["decisions"] == ["D-001"]


def report(text: str, cited: list[str], target: str | None = "t") -> AnalystReport:
    return AnalystReport(
        title="R",
        sections=[
            {"title": "S", "paragraphs": [{"text": text, "about_target": target, "cited_decisions": cited}]}
        ],
    )


@pytest.fixture
def report_validator() -> ReportValidator:
    lco = lco_with([("dsl", ["Host"], False), ("dsl", ["Host"], True), ("dsl", ["Net"], False)])
    metrics = {"flat": {"baseline.t.p_success": 0.5}}
    findings = {"t": {"decisions": ["D-001", "D-002"], "paths": []}}
    return ReportValidator(lco, metrics, findings, allowed_tokens={"db01"})


def codes(validator: ReportValidator, r: AnalystReport) -> set[str]:
    return {d.code for d in validator.check(r)}


def test_report_valid(report_validator) -> None:
    assert (
        codes(report_validator, report("db01 falls with {{metric:baseline.t.p_success}} (D-001).", ["D-001"]))
        == set()
    )


def test_report_raw_number_rejected(report_validator) -> None:
    assert "REPORT_RAW_NUMBER" in codes(report_validator, report("Success in 50 % of runs.", []))


def test_report_invalidated_decision_rejected(report_validator) -> None:
    assert "REPORT_INVALID_DECISION" in codes(report_validator, report("Because of a decision.", ["D-002"]))


def test_report_unlinked_and_unknown(report_validator) -> None:
    assert "REPORT_UNLINKED_DECISION" in codes(report_validator, report("Because.", ["D-003"]))
    assert "REPORT_UNKNOWN_METRIC" in codes(report_validator, report("{{metric:nope}}", []))
    assert "REPORT_UNKNOWN_TARGET" in codes(report_validator, report("x", [], target="other"))
