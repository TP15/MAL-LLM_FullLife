"""WP7 M3 (experiment engine) and M4 (historical baseline), offline with the fake provider and judges."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mal_copilot.evaluation import baseline
from mal_copilot.evaluation.experiments import ACTOR, ExperimentEngine
from mal_copilot.evaluation.models import Budget
from mal_copilot.evaluation.scoring import current_records, score_experiment
from mal_copilot.evaluation.store import EvalStore, MemoryKV
from mal_copilot.lco.models import ArtifactKind, StageId, StageStatus

ROOT = Path(__file__).resolve().parents[2]
R = ROOT / "eval" / "cases" / "R"
JUDGES = ["fake-a", "fake-b", "fake-c"]
OVERRIDES = {
    "factors": {"provider": ["fake"], "pipeline": ["copilot", "baseline"]},
    "repetitions": 2,
    "judges": JUDGES,
}


@pytest.fixture
def engine(settings, repo, blobs) -> ExperimentEngine:
    return ExperimentEngine(settings, repo, blobs, EvalStore(MemoryKV()))


@pytest.fixture
def q1(engine):
    engine.create("Q1", OVERRIDES, "q1-test")
    return engine.run("q1-test")


def test_templates_load(engine):
    ids = [t.id for t in engine.templates()]
    assert ids == sorted(ids) and {"Q1", "Q2", "Q2b", "Q3", "Q10"} <= set(ids)


def test_q1_fake_two_conditions_two_repetitions(engine, repo, q1):
    assert q1.status == "finished"
    assert [c.id for c in q1.manifest.conditions] == ["copilot", "baseline"]
    assert len(q1.units) == 4
    status = {u.condition_id: u.status for u in q1.units}
    # the ER 2025 MAL-LLM output (replayed by the baseline fixture) fails the mal-toolbox check, see M4 test
    assert status == {"copilot": "done", "baseline": "failed_validation"}
    for u in q1.units:
        lco = repo.get_run(u.run_id)
        assert lco.eval_tag is not None and lco.eval_tag.unit_id == u.unit_id
        assert u.recording_uri and u.manifest_hash == q1.manifest.hash
        assert all(e.purpose.startswith("eval_") for e in lco.token_ledger)
        # stage-1-only experiments stop at the gate: nothing approves without a later stage (FR-12)
        assert lco.stage_status[StageId.DSL] != StageStatus.APPROVED
        assert not any(g.actor == ACTOR for g in lco.gate_events)
    records = current_records(engine, "q1-test")
    by_scorer = {(r.scorer, r.judge) for r in records}
    assert ("compiler", None) in by_scorer and ("cost", None) in by_scorer
    assert {j for s, j in by_scorer if s == "requirements"} == {*JUDGES, "majority"}
    assert not [r for r in records if r.error]


def test_rerun_is_idempotent(engine, repo, q1):
    runs = len(repo.list_runs())
    scores = len(engine.store.scores("q1-test"))
    again = engine.run("q1-test")
    assert len(repo.list_runs()) == runs
    assert len(engine.store.scores("q1-test")) == scores
    assert [u.run_id for u in again.units] == [u.run_id for u in q1.units]


def test_manifest_hash_ignores_commit(engine, monkeypatch):
    spec = engine.template("Q1")
    monkeypatch.setenv("MALC_GIT_COMMIT", "a" * 40)
    first = engine.manifest(spec, "x")
    monkeypatch.setenv("MALC_GIT_COMMIT", "b" * 40)
    second = engine.manifest(spec, "x")
    assert first.commit != second.commit and first.hash == second.hash
    assert "baseline/mal_llm_2025" in first.prompt_hashes


def test_dry_run_and_budget(engine):
    engine.create("Q1", OVERRIDES, "q1-budget")
    dry = engine.dry_run("q1-budget")
    assert dry["units"] == 4 and dry["units_to_run"] == 4
    assert dry["per_provider"]["fake"]["runs"] == 4
    assert dry["per_provider"]["judge:fake-a"]["llm_calls"] == 4  # one requirements call per language
    doc = engine.run("q1-budget", budget=Budget(tokens=1), score=False)
    statuses = [u.status for u in doc.units]
    assert statuses[0] == "done" and set(statuses[1:]) == {"not_run_budget"}
    assert doc.tokens_used > 1


def test_pilot_runs_one_unit_per_condition(engine):
    engine.create("Q1", OVERRIDES, "q1-pilot")
    doc = engine.run("q1-pilot", pilot=True)
    pilots = [u for u in doc.units if u.pilot]
    assert len(pilots) == 2 and all(u.run_id for u in pilots)
    assert doc.status == "created"
    assert engine.dry_run("q1-pilot")["estimate_source"] == "pilot ledger"


def test_recording_replays_offline(engine, blobs, q1):
    unit = q1.units[0]
    recording = json.loads(blobs.get(unit.recording_uri, unit.recording_sha256))
    assert any(k.startswith("dsl/") for k in recording)


# ---- M4: historical baseline (D-044) ---------------------------------------------------------------


def test_baseline_transpiler_reproduces_er2025_output():
    answer = (R / "references" / "mal_llm.json").read_text(encoding="utf-8")
    _, source = baseline.transpile(answer)
    assert source == (R / "references" / "mal_llm.mal").read_text(encoding="utf-8").rstrip("\n")


def test_baseline_fixture_runs_through_the_legacy_schema(engine, repo, blobs, q1):
    unit = next(u for u in q1.units if u.condition_id == "baseline")
    lco = repo.get_run(unit.run_id)
    assert [e.purpose for e in lco.token_ledger] == ["eval_baseline"]
    art = lco.latest_artifact(StageId.DSL, ArtifactKind.MAL_SOURCE)
    assert art is not None and art.validation is not None
    # the fixture is the ER 2025 answer: the stored language is the ER 2025 MAL-LLM output byte for byte
    expected = (R / "references" / "mal_llm.mal").read_text(encoding="utf-8").rstrip("\n")
    assert blobs.get(art.blob_uri, art.sha256).decode() == expected
    # ... and the independent validator rejects it (inverted association roles), as it would have in 2025
    assert not art.validation.passed
    assert [d.code for d in art.validation.diagnostics if d.severity == "error"] == ["MALC_SEMANTIC"]
    assert lco.latest_artifact(StageId.DSL, ArtifactKind.MAL_JSON) is None


def test_offline_rescoring_uses_stored_answers(engine, q1):
    before = {r.record_id: r for r in current_records(engine, "q1-test")}
    again = score_experiment(engine, "q1-test", force=True, offline=True)
    for r in again:
        assert r.error is None
        assert r.values == before[r.record_id].values
        assert all(u.cached for u in r.usage)
