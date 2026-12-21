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
    engine.create("A-SYN", OVERRIDES, "q1-test")
    return engine.run("q1-test")


def test_templates_are_the_use_cases(engine):
    """D-079: six use cases replace the Q templates; B-DOC and B-DOC-OVR are their ablations (D-085)."""
    ids = [t.id for t in engine.templates()]
    assert ids == ["A-CAL", "A-ROLE", "A-SEM", "A-SYN", "B-ADH", "B-DOC-OVR", "B-DOC", "B-OVR"]
    spec = {t.id: t for t in engine.templates()}
    assert spec["A-SYN"].factors.provider == ["gemini", "anthropic", "openai"]
    assert spec["A-ROLE"].factors.pipeline == ["baseline_rolefix"]
    assert spec["A-SEM"].models == {"gemini": "gemini-4-carbon"} and spec["A-SEM"].repetitions == 3
    assert "jaccard" not in spec["A-SEM"].scorers and spec["A-CAL"].scorers == [
        "compiler",
        "requirements",
        "expert",
    ]
    assert spec["B-ADH"].fixed_stage == spec["B-OVR"].fixed_stage == "reference"
    assert spec["B-ADH"].hypotheses and spec["B-OVR"].perturbation == "override_reference_decision"
    # D-085: B-DOC / B-DOC-OVR = B-ADH / B-OVR on the reference language without user info
    for doc, base in (("B-DOC", "B-ADH"), ("B-DOC-OVR", "B-OVR")):
        assert (
            spec[doc].reference_documentation == "stripped" and spec[base].reference_documentation == "as_is"
        )
        assert spec[doc].factors == spec[base].factors and spec[doc].perturbation == spec[base].perturbation
        assert spec[doc].cases == spec[base].cases and spec[doc].hypotheses
    stripped = spec["B-ADH"].model_copy(update={"reference_documentation": "stripped"})
    assert engine.manifest(stripped, "x").hash != engine.manifest(spec["B-ADH"], "x").hash
    assert all(t.factors.retrieval == ["off"] for t in engine.templates() if t.generation == "stage1")


def test_pinned_model_of_a_provider(engine):
    """A-SEM: a fixed Gemini version for this experiment, whatever the configured default (D-079)."""
    doc = engine.create("A-SEM", {"judges": []}, "a-sem-models")
    assert {c.model for c in doc.manifest.conditions} == {"gemini-4-carbon"}
    assert {c.pipeline for c in doc.manifest.conditions} == {"copilot", "baseline"}


def test_baseline_rolefix_puts_the_roles_on_the_notebook_side():
    """A-ROLE: the notebook's association line, the rest of the transpiler unchanged (D-044, D-079)."""
    answer = (R / "references" / "mal_llm.json").read_text(encoding="utf-8")
    _, plain = baseline.transpile(answer)
    _, fixed = baseline.transpile(answer, rolefix=True)
    notebook = (ROOT / "eval" / "baselines" / "mal_llm_2025" / "notebook_cell_12.py.txt").read_text()
    assert "[{assoc['end2_role_name']}] {assoc['end1_multiplicity']}" in notebook  # the line we reproduce
    plain_lines, fixed_lines = plain.splitlines(), fixed.splitlines()
    start = plain_lines.index("associations {")
    assert plain_lines[:start] == fixed_lines[:start]  # assets, steps and TTCs unchanged
    data = json.loads(answer)
    first = data["association_definitions"][0]
    assert f"[{first['end2_role_name']}]" in fixed_lines[start + 1].split("<--")[0]
    from mal_copilot.validators.malc import MalcValidator

    assert not MalcValidator(None, 30).validate(plain).passed  # the ER 2025 finding (D-044)
    assert MalcValidator(None, 30).validate(fixed).passed  # ... is the role error alone


def test_legacy_defects_of_the_baseline(engine, q1):
    """A-ROLE: silent defects are counted on baseline units only (deterministic, D-079)."""
    records = [r for r in current_records(engine, "q1-test") if r.scorer == "legacy_defects"]
    base = [r for r in records if r.condition_id == "baseline"]
    assert base and all(r.values["baseline_answer"] is True for r in base)
    assert all(isinstance(r.values["silent_defects"], int) for r in base)
    assert all(r.values == {"baseline_answer": False} for r in records if r.condition_id == "copilot")


def test_silent_defect_counts():
    from mal_copilot.evaluation.scorers.legacy_defects import defects

    answer = {
        "asset_definitions": [
            {
                "asset_name": "Host",
                "attack_steps": [
                    {"attackstep_name": "a", "attackstep_type": "and", "ttc_distribution": None},
                    {"attackstep_name": "b", "attackstep_type": "maybe", "ttc_distribution": None},
                    {
                        "attackstep_name": "c",
                        "attackstep_type": "AND",
                        "ttc_distribution": {"type": "Binomial", "n": 5, "p": 0.5, "a": 1.0},
                    },
                    {
                        "attackstep_name": "d",
                        "attackstep_type": "OR",
                        "ttc_distribution": {"type": "TruncatedNormal", "mu": 2.0, "variance": 4.0},
                    },
                ],
            }
        ]
    }
    source = "\n".join(
        [
            "asset Host {",
            "    | a",
            "    | b",
            "    & c [Binomial(0.5,5)]",
            "    | d [TruncatedNormal(2.0,4.0)]",
            "}",
        ]
    )
    counts = defects(answer, source)
    assert counts["and_to_or"] == 1 and counts["unknown_step_type"] == 1
    assert counts["ttc_order_mismatch"] == 1 and counts["ttc_params_dropped"] == 1
    assert counts["ttc_variance_as_sd"] == 1 and counts["silent_defects"] == 5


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
    spec = engine.template("A-SYN")
    monkeypatch.setenv("MALC_GIT_COMMIT", "a" * 40)
    first = engine.manifest(spec, "x")
    monkeypatch.setenv("MALC_GIT_COMMIT", "b" * 40)
    second = engine.manifest(spec, "x")
    assert first.commit != second.commit and first.hash == second.hash
    assert "baseline/mal_llm_2025" in first.prompt_hashes


def test_dry_run_and_budget(engine):
    engine.create("A-SYN", OVERRIDES, "q1-budget")
    dry = engine.dry_run("q1-budget")
    assert dry["units"] == 4 and dry["units_to_run"] == 4
    assert dry["per_provider"]["fake"]["runs"] == 4
    assert dry["per_provider"]["judge:fake-a"]["llm_calls"] == 4  # one requirements call per language
    doc = engine.run("q1-budget", budget=Budget(tokens=1), score=False)
    statuses = [u.status for u in doc.units]
    assert statuses[0] == "done" and set(statuses[1:]) == {"not_run_budget"}
    assert doc.tokens_used > 1


def test_pilot_runs_one_unit_per_condition(engine):
    engine.create("A-SYN", OVERRIDES, "q1-pilot")
    doc = engine.run("q1-pilot", pilot=True)
    pilots = [u for u in doc.units if u.pilot]
    assert len(pilots) == 2 and all(u.run_id for u in pilots)
    assert doc.status == "created"
    assert engine.dry_run("q1-pilot")["estimate_source"] == "pilot ledger"
    # the pilot is scored and can be shown in the tables (marked), the main table stays empty
    from mal_copilot.evaluation.tables import PILOT_NOTE, build_table

    main = build_table(engine, "A", "q1-pilot")
    pilot = build_table(engine, "A", "q1-pilot", pilot=True)
    n = main.columns.index("n")
    assert {r[n] for r in main.rows[2:]} == {"0"}
    assert {r[n] for r in pilot.rows[2:]} == {"1"}
    assert pilot.footer[0] == PILOT_NOTE and PILOT_NOTE not in main.footer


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


def test_activity_log_shows_steps_and_model_calls(engine, q1):
    """D-048: the progress view sees the steps of a unit and every model call."""
    doc = engine.get("q1-test")
    messages = [e.message for e in doc.log]
    assert any(m.startswith("stage 1: copilot generates the language") for m in messages)
    assert any(m.startswith("calling fake") for m in messages)
    assert any(m.startswith("model answered (dsl/generation") for m in messages)
    assert any(m.startswith("scoring unit 1/") for m in messages)
    assert messages[-1] == "finished" and doc.phase is None and doc.heartbeat_at is not None
    unit = next(u for u in doc.units if u.status == "done")
    assert unit.step is None and unit.started_at and unit.finished_at and unit.finished_at >= unit.started_at


def test_log_is_capped(engine, settings):
    engine.settings = settings.model_copy(update={"eval_log_max": 5})
    engine.create("A-SYN", OVERRIDES | {"repetitions": 1}, "q1-cap")
    engine.run("q1-cap")
    assert len(engine.get("q1-cap").log) == 5


def test_dead_worker_is_marked_interrupted_and_resumes(engine):
    """D-048: a "running" experiment without a live worker never stays running (no endless polling)."""
    from datetime import timedelta

    from mal_copilot.evaluation.experiments import WORKER_ID
    from mal_copilot.lco.models import utcnow

    engine.create("A-SYN", OVERRIDES | {"repetitions": 1}, "q1-dead")

    def crashed(d):  # what a killed worker leaves behind
        d.status, d.worker, d.heartbeat_at = "running", WORKER_ID, utcnow()
        d.units[0].status, d.units[0].step = "running", "stage 1: copilot generates the language"
        d.units[0].started_at = utcnow()

    engine.store.update("q1-dead", crashed)
    doc = engine.get("q1-dead")
    assert doc.status == "interrupted" and "Start" in doc.message
    assert doc.units[0].status == "pending" and doc.units[0].step is None
    assert doc.units[0].started_at is None  # no ever-growing duration for a reset unit
    assert doc.log[-1].level == "warning"

    # another process with a fresh heartbeat still counts as running; a stale one does not
    def elsewhere(d, age):
        d.status, d.worker, d.heartbeat_at = "running", "other-host:1:abc", utcnow() - age

    engine.store.update("q1-dead", lambda d: elsewhere(d, timedelta(seconds=30)))
    assert engine.get("q1-dead").status == "running"
    stale = timedelta(seconds=engine.settings.eval_stale_after_s + 1)
    engine.store.update("q1-dead", lambda d: elsewhere(d, stale))
    assert engine.get("q1-dead").status == "interrupted"

    # a restarted server on the same host (other pid, or the same pid in a container) does not wait
    import os
    import socket
    import subprocess
    import sys

    gone = subprocess.run(
        [sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True
    )
    host = socket.gethostname()
    for worker in (f"{host}:{gone.stdout.strip()}:dead0001", f"{host}:{os.getpid()}:dead0002"):

        def restarted(d, w=worker):
            d.status, d.worker, d.heartbeat_at = "running", w, utcnow()

        engine.store.update("q1-dead", restarted)
        assert engine.get("q1-dead").status == "interrupted", worker

    resumed = engine.run("q1-dead")
    assert resumed.status == "finished"
    assert all(u.status in ("done", "failed_validation") for u in resumed.units)


def test_background_start_is_running_until_the_worker_ends(engine, monkeypatch):
    import threading

    gate = threading.Event()
    original = engine._run

    def slow(*args):
        gate.wait(10)
        return original(*args)

    monkeypatch.setattr(engine, "_run", slow)
    engine.create("A-SYN", OVERRIDES | {"repetitions": 1}, "q1-bg")
    started = engine.start("q1-bg", background=True)
    assert started.status == "running" and engine.is_active("q1-bg")
    assert engine.get("q1-bg").status == "running"  # the liveness check sees the live worker
    gate.set()
    engine._workers["q1-bg"].join(30)
    assert engine.get("q1-bg").status == "finished" and not engine.is_active("q1-bg")


def test_experiment_runs_go_to_the_chosen_project(engine, repo):
    """D-053: an experiment created in a project puts its runs there; unknown projects fail early."""
    from mal_copilot.projects import ProjectNotFound

    project = engine.projects.create("Paper Q1", "user project")
    with pytest.raises(ProjectNotFound):
        engine.create("A-SYN", OVERRIDES, "q1-nowhere", project_id="missing")
    engine.create("A-SYN", OVERRIDES, "q1-in-project", project_id=project.project_id)
    doc = engine.run("q1-in-project", pilot=True, score=False)
    runs = {u.run_id for u in doc.units if u.run_id}
    assert runs and runs <= {r.run_id for r in repo.list_runs(None, project.project_id)}
    assert not engine.projects.exists("eval-q1-in-project")
