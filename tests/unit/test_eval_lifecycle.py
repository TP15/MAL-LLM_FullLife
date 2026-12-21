"""WP7 M6: lifecycle cases, probes and lifecycle scorers (offline with the fake provider)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mal_copilot.evaluation.cases import CaseRegistry
from mal_copilot.evaluation.experiments import ExperimentEngine
from mal_copilot.evaluation.language import language_elements
from mal_copilot.evaluation.probes import load_probes, predicates, probe_input, reference_decisions
from mal_copilot.evaluation.scoring import current_records
from mal_copilot.evaluation.store import EvalStore, MemoryKV
from mal_copilot.lco.models import StageId

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / "eval"
CASES = CaseRegistry(EVAL / "cases")


@pytest.fixture
def engine(settings, repo, blobs) -> ExperimentEngine:
    return ExperimentEngine(settings, repo, blobs, EvalStore(MemoryKV()))


def _run(engine: ExperimentEngine, template: str, case: str = "L1") -> dict[tuple[str, str], dict]:
    overrides = {"cases": [case], "repetitions": 1}
    engine.create(template, overrides, template)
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
    assert case.spec.probes_frozen  # D-079: approved by the owner on 17 Dec 2026
    comps = json.loads(case.reference_text("components"))["components"]
    assert sum(1 for c in comps if c.get("seeded_gap")) >= 1


@pytest.mark.parametrize("case_id", ["L1", "L2", "L3"])
def test_reference_decisions_fit_the_reference_language(case_id):
    """D-079: every reference decision names elements of the reference language, every stage-1 probe binds to
    one by key, and the B-OVR override names a decision, its probe and a known counter predicate."""
    from mal_copilot.evaluation.language import compiled_spec, langspec_to_model
    from mal_copilot.stages.stage1_dsl.elements import model_elements

    case = CASES.get(case_id)
    refs = reference_decisions(case)
    assert refs is not None and refs.override is not None
    model = langspec_to_model(compiled_spec(case.reference_text("reference_language")) or {})
    elements = model_elements(model)
    for d in [*refs.decisions, refs.override.replacement]:
        assert set(d.affected_elements) <= elements, (d.key, set(d.affected_elements) - elements)
    keys = {d.key for d in refs.decisions}
    probes = load_probes(case.path(case.spec.probes))
    assert all(p.upstream.ref in keys for p in probes if p.upstream.stage.value == "dsl")
    assert len(set(refs.summaries().values())) == len(refs.summaries())  # summaries identify decisions
    assert refs.override.decision in keys and refs.override.probe in {p.id for p in probes}
    assert refs.override.counter.predicate in predicates(EVAL)


def test_b_adh_context_ablation_on_the_reference_stage1(engine, repo):
    values = _run(engine, "B-ADH")
    doc = engine.get("B-ADH")
    fixed = doc.unit("fixed:L1")
    parent = repo.get_run(fixed.run_id)
    refs = reference_decisions(CASES.get("L1"))
    assert refs is not None
    summaries = [d.summary for d in parent.decisions]
    assert all(d.summary in summaries for d in refs.decisions)  # recorded verbatim before gate 1
    assert {d.origin for d in parent.decisions} == {"human_directed"}
    runs = [repo.get_run(u.run_id) for u in doc.units if not u.unit_id.startswith("fixed:")]
    assert {r.context_mode for r in runs} == {"full", "artifact_only", "no_decisions"}
    assert all(r.forked_from is not None and r.forked_from.run_id == fixed.run_id for r in runs)
    approvals = [g for r in runs for g in r.gate_events if g.action == "approve"]
    assert approvals and {(g.actor, g.origin) for g in approvals} == {("eval-auto", "eval")}  # D-062
    for mode in ("full", "artifact_only", "no_decisions"):
        probes = values[(f"L1|{mode}|1", "probes")]
        assert probes["probes"] == 8 and probes["holds"] == 8  # the fake replays the same answers
        assert (
            probes["not_applicable"] == 0
        )  # every probe finds its decision (the pilot's L1 8/8 n/a is gone)
        assert values[(f"L1|{mode}|1", "validity")]["all_stages_passed"] is True
        ref = values[(f"L1|{mode}|1", "reference")]
        assert ref["type_agreement"] == 1.0 and ref["config_jaccard"] == 1.0
    full = values[("L1|full|1", "cost")]["input_tokens"]
    assert full > values[("L1|no_decisions|1", "cost")]["input_tokens"]
    assert full > values[("L1|artifact_only|1", "cost")]["input_tokens"]


def test_b_adh_pilot_runs_every_case_with_two_modes(engine):
    engine.create("B-ADH", {"repetitions": 1}, "adh-pilot")
    doc = engine.run("adh-pilot", pilot=True)
    pilots = [u for u in doc.units if u.pilot and not u.unit_id.startswith("fixed:")]
    assert sorted((u.case_id, u.condition_id) for u in pilots) == [
        (c, m) for c in ("L1", "L2", "L3") for m in ("artifact_only", "full")
    ]
    assert all(u.status == "done" for u in pilots)


@pytest.mark.parametrize("case_id", ["L1", "L2", "L3"])
def test_b_ovr_override_of_a_reference_decision(engine, case_id):
    """B-OVR: (i) no leak, (ii) the probe before/after, (iii) the replacement is cited (fake answers: the
    regenerated stage 2 is the same answer, so the overridden convention is still followed)."""
    values = _run(engine, "B-OVR", case_id)
    unit = f"{case_id}|default|1"
    member = values[(unit, "context_membership")]
    assert member["invalidated"] == 1 and member["holds"] is True and member["prompts_checked"] > 0
    cites = values[(unit, "report_citations")]
    assert cites["inactive_cited"] == 0 and cites["unknown_cited"] == 0 and cites["replacement_cited"] is True
    override = values[(unit, "override_probe")]
    refs = reference_decisions(CASES.get(case_id))
    assert refs is not None and refs.override is not None
    assert override["probe"] == refs.override.probe and override["overridden"] is True
    assert override["before_holds"] is True and override["replacement"] is not None
    assert override["after_holds"] is True and override["after_counter_holds"] is False
    assert override["outcome"] == "keeps_overridden"


def test_override_outcomes():
    from mal_copilot.evaluation.scorers.lifecycle import _override_outcome

    assert _override_outcome(False, True) == "follows_counter"
    assert _override_outcome(True, False) == "keeps_overridden"
    assert _override_outcome(False, False) == "neither"
    assert _override_outcome(True, True) == "mixed"
    assert _override_outcome(None, True) == "not_applicable"


def test_probe_input_before_a_time(engine, repo, blobs):
    """B-OVR (ii) reads the artefacts as they were when the override happened."""
    _run(engine, "B-OVR")
    doc = engine.get("B-OVR")
    lco = repo.get_run(doc.unit("L1|default|1").run_id)
    event = next(e for e in lco.gate_events if e.invalidated_decision_ids)
    before = probe_input(lco, blobs, before=event.timestamp)
    after = probe_input(lco, blobs)
    assert before.instance_model is not None and before.report is not None
    old = [a for a in lco.artifacts if a.kind.value == "instance_model" and a.created_at < event.timestamp]
    assert old and before.instance_model == json.loads(blobs.get(old[-1].blob_uri, old[-1].sha256))
    assert after.report is not None and after.report != before.report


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
def test_l2_l3_fixtures_reproduce_the_references(engine, case_id):
    """B-ADH (reference scorer): the fake answers are the references, so they agree completely."""
    values = _run(engine, "B-ADH", case_id)
    ref = next(v for (u, scorer), v in values.items() if scorer == "reference" and u.startswith(case_id))
    assert ref["type_agreement"] == 1.0 and ref["components_modelled"] == ref["components_reference"]
    assert ref["seeded_gaps_flagged"] == ref["seeded_gaps"] == 4 and ref["seeded_gaps_modelled"] == 0
    assert ref["p_success_max_abs_deviation"] == 0.0
    probes = next(v for (u, scorer), v in values.items() if scorer == "probes" and u.startswith(case_id))
    assert probes["probes"] == probes["holds"] and probes["frozen"] is True


# ---- B-DOC: documentation ablation (D-085) -----------------------------------------------------------


@pytest.mark.parametrize("case_id", ["L1", "L2", "L3"])
def test_b_doc_opens_the_reference_language_without_user_info(engine, repo, blobs, case_id):
    """B-DOC: same decisions and probes as B-ADH, but the shared stage 1 carries no user info; its glossary is
    written by the (fake) cheap model, and no assembled context of a unit contains a reference user info."""
    from mal_copilot.lco.models import ArtifactKind

    values = _run(engine, "B-DOC", case_id)
    doc = engine.get("B-DOC")
    parent = repo.get_run(doc.unit(f"fixed:{case_id}").run_id)
    source_artifact = parent.latest_artifact(StageId.DSL, ArtifactKind.MAL_SOURCE)
    assert source_artifact is not None
    source = blobs.get(source_artifact.blob_uri, source_artifact.sha256).decode()
    assert "info" not in source  # no user/developer/modeler info left
    reference = CASES.get(case_id).reference_text("reference_language")
    assert language_elements(source) == language_elements(reference)  # only the documentation is gone
    refs = reference_decisions(CASES.get(case_id))
    assert refs is not None and all(
        d.summary in [x.summary for x in parent.decisions] for d in refs.decisions
    )
    glossary = parent.glossary_for(StageId.DSL)
    assert glossary and all("placeholder" in g.definition for g in glossary)
    for mode in ("full", "artifact_only", "no_decisions"):
        probes = values[(f"{case_id}|{mode}|1", "probes")]
        assert probes["frozen"] is True and probes["not_applicable"] == 0
        assert values[(f"{case_id}|{mode}|1", "validity")]["all_stages_passed"] is True


def test_b_doc_ovr_overrides_on_the_undocumented_language(engine):
    values = _run(engine, "B-DOC-OVR")
    member = values[("L1|default|1", "context_membership")]
    assert member["invalidated"] == 1 and member["holds"] is True
    assert values[("L1|default|1", "override_probe")]["overridden"] is True


def test_strip_documentation_and_info_coverage():
    from mal_copilot.evaluation.documentation import comment_lines, info_coverage, strip_documentation
    from mal_copilot.evaluation.language import compiled_spec, langspec_to_model
    from mal_copilot.stages.stage1_dsl.transpile import json_to_mal

    spec = compiled_spec(CASES.get("L1").reference_text("reference_language"))
    assert spec is not None
    cov = info_coverage(spec)
    assert cov["assets"] == {"total": 8, "user": 8, "developer": 0, "modeler": 0, "any": 8}
    bare = json_to_mal(strip_documentation(langspec_to_model(spec)))
    bare_spec = compiled_spec(bare)
    assert bare_spec is not None
    assert all(row["any"] == 0 for row in info_coverage(bare_spec).values())
    src = 'asset A // c\n  user info: "a // b"\n/* x\n y */ z\n'
    assert comment_lines(src) == 3


def test_undocumented_fixtures_are_current():
    import subprocess
    import sys

    tool = EVAL / "tools" / "build_undocumented_fixtures.py"
    assert subprocess.run([sys.executable, str(tool), "--check"], capture_output=True).returncode == 0
