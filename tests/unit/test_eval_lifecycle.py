"""WP7 M6: lifecycle cases, probes and lifecycle scorers (offline with the fake provider)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mal_copilot.evaluation.cases import CaseRegistry
from mal_copilot.evaluation.experiments import ExperimentEngine
from mal_copilot.evaluation.probes import load_probes, predicates
from mal_copilot.evaluation.scoring import current_records
from mal_copilot.evaluation.store import EvalStore, MemoryKV

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / "eval"
CASES = CaseRegistry(EVAL / "cases")


@pytest.fixture
def engine(settings, repo, blobs) -> ExperimentEngine:
    return ExperimentEngine(settings, repo, blobs, EvalStore(MemoryKV()))


def _run(engine: ExperimentEngine, template: str, case: str = "L1") -> dict[tuple[str, str], dict]:
    engine.create(template, {"cases": [case], "repetitions": 1}, template)
    doc = engine.run(template)
    assert doc.status == "finished" and not doc.failures
    records = current_records(engine, template)
    assert not [r for r in records if r.error]
    return {(r.unit_id, r.scorer): r.values for r in records}


@pytest.mark.parametrize("case_id", ["L1", "L2", "L3"])
def test_lifecycle_cases_and_probe_files(case_id):
    case = CASES.get(case_id)
    assert case.spec.kind == "lifecycle" and case.spec.probes
    probes = load_probes(case.path(case.spec.probes))
    assert 6 <= len(probes) <= 10 and len({p.id for p in probes}) == len(probes)
    known = predicates(EVAL)
    assert all(p.predicate in known for p in probes)
    assert case.spec.probes_frozen  # frozen after the owner's review (M6)
    comps = json.loads(case.reference_text("components"))["components"]
    assert sum(1 for c in comps if c.get("seeded_gap")) >= 1


def test_q6_context_ablation_with_fixed_stage1(engine, repo):
    values = _run(engine, "Q6")
    doc = engine.get("Q6")
    fixed = doc.unit("fixed:L1")
    runs = [repo.get_run(u.run_id) for u in doc.units if not u.unit_id.startswith("fixed:")]
    assert {r.context_mode for r in runs} == {"full", "artifact_only", "no_decisions"}
    assert all(r.forked_from is not None and r.forked_from.run_id == fixed.run_id for r in runs)
    approvals = [g for r in runs for g in r.gate_events if g.action == "approve"]
    assert approvals and {(g.actor, g.origin) for g in approvals} == {("eval-auto", "eval")}  # D-062
    for mode in ("full", "artifact_only", "no_decisions"):
        probes = values[(f"L1|{mode}|1", "probes")]
        assert probes["probes"] == 8 and probes["holds"] == 8  # the fake replays the same answers
        assert values[(f"L1|{mode}|1", "validity")]["all_stages_passed"] is True
    full = values[("L1|full|1", "cost")]["input_tokens"]
    assert full > values[("L1|artifact_only|1", "cost")]["input_tokens"]


def test_q9_reference_agreement(engine):
    values = _run(engine, "Q9")
    ref = values[("L1|full|1", "reference")]
    assert ref["type_agreement"] == 1.0 and ref["links_recall"] == 1.0
    assert ref["p_success_max_abs_deviation"] == 0.0
    assert ref["seeded_gaps_flagged"] == 1 and ref["seeded_gaps_modelled"] == 0


def test_q7_override_invalidated_decision_never_in_context(engine):
    values = _run(engine, "Q7")
    member = values[("L1|default|1", "context_membership")]
    assert member["invalidated"] == 1 and member["holds"] is True and member["prompts_checked"] > 0
    cites = values[("L1|default|1", "report_citations")]
    assert cites["inactive_cited"] == 0 and cites["unknown_cited"] == 0 and cites["replacement_cited"] is True


def test_q8_and_q10_on_recorded_runs(engine):
    _run(engine, "Q6")
    engine.create("Q8", {}, "Q8")
    engine.run("Q8")
    size = {r.unit_id: r.values for r in current_records(engine, "Q8")}
    assert size["Q6|L1|artifact_only|1"]["instance:tier1_tokens"] == 0
    assert (
        size["Q6|L1|full|1"]["instance:tier1_tokens"] > size["Q6|L1|no_decisions|1"]["instance:tier1_tokens"]
    )
    engine.create("Q10", {"seeds": 3}, "Q10")
    engine.run("Q10")
    replay = {r.unit_id: r.values for r in current_records(engine, "Q10")}
    assert all(v["replay_identical"] for k, v in replay.items() if not k.startswith("seeds|"))
    assert replay["seeds|L1"]["seeds"] == 3 and replay["seeds|L1"]["p_success_spread"] is not None


@pytest.mark.parametrize("case_id", ["L1", "L2", "L3"])
def test_lifecycle_references_valid_and_reproducible(case_id):
    """References pass the gate validators and their metrics are reproduced by the simulation job (D-047)."""
    import importlib.util

    path = EVAL / "tools" / "build_lifecycle_references.py"
    spec = importlib.util.spec_from_file_location("build_lifecycle_references", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.build(case_id, check_only=True) == []
    assert CASES.get(case_id).has_reference("reference_metrics")


@pytest.mark.parametrize("case_id", ["L2", "L3"])
def test_l2_l3_run_offline_with_perturbation(engine, case_id):
    """Fixtures of L2/L3 (build_lifecycle_fixtures.py): all stages pass, every frozen probe holds against the
    reference answers, and after the Q7 override the report cites only active decisions."""
    values = _run(engine, "Q7", case_id)
    unit = f"{case_id}|default|1"
    probes = values[(unit, "probes")]
    assert probes["probes"] == probes["holds"] and probes["frozen"] is True
    cites = values[(unit, "report_citations")]
    assert cites["inactive_cited"] == 0 and cites["unknown_cited"] == 0 and cites["replacement_cited"] is True
    assert values[(unit, "context_membership")]["holds"] is True


@pytest.mark.parametrize("case_id", ["L2", "L3"])
def test_l2_l3_fixtures_reproduce_the_references(engine, case_id):
    """Q9 (reference scorer): the fake answers are the references, so they agree completely."""
    values = _run(engine, "Q9", case_id)
    ref = next(v for (u, scorer), v in values.items() if scorer == "reference" and u.startswith(case_id))
    assert ref["type_agreement"] == 1.0 and ref["components_modelled"] == ref["components_reference"]
    assert ref["seeded_gaps_flagged"] == ref["seeded_gaps"] == 4 and ref["seeded_gaps_modelled"] == 0
    assert ref["p_success_max_abs_deviation"] == 0.0
