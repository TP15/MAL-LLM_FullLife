"""D-077: an evaluation experiment is deleted with its runs, recordings and scores."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mal_copilot.api.app import create_app
from mal_copilot.api.eval_routes import service_for
from mal_copilot.config import Settings
from mal_copilot.pipeline import build_copilots
from mal_copilot.projects import evaluation_project_id

FAKE = {
    "factors": {"provider": ["fake"], "pipeline": ["copilot", "baseline"]},
    "repetitions": 1,
    "judges": ["fake-a", "fake-b", "fake-c"],
}


@pytest.fixture
def setup(tmp_path: Path):
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        storage_backend="local",
        local_data_dir=str(tmp_path / "data"),
        llm_provider="fake",
        eval_synchronous=True,
    )
    copilots = build_copilots(settings)
    client = TestClient(create_app(lambda: copilots))
    r = client.post(
        "/v1/eval/experiments", json={"template": "A-SYN", "experiment_id": "del-q1", "overrides": FAKE}
    )
    assert r.status_code == 201
    assert client.post("/v1/eval/experiments/del-q1/start").json()["status"] == "finished"
    return client, copilots, tmp_path / "data"


def _run_ids(client: TestClient) -> list[str]:
    units = client.get("/v1/eval/experiments/del-q1/status").json()["unit_list"]
    return [u["run_id"] for u in units if u["run_id"]]


def test_delete_removes_runs_scores_recordings_and_own_project(setup):
    client, copilots, data = setup
    runs = _run_ids(client)
    assert len(runs) == 2
    svc = service_for(copilots)
    assert svc.engine.store.scores("del-q1")
    assert any(p.name == "eval-del-q1" for p in data.rglob("eval-del-q1"))
    project = evaluation_project_id("del-q1")
    assert client.get(f"/v1/projects/{project}").status_code == 200
    # a single run of the experiment is still refused (D-063)
    assert client.delete(f"/v1/runs/{runs[0]}").json()["code"] == "RUN_IN_EXPERIMENT"

    r = client.delete("/v1/eval/experiments/del-q1")
    assert r.status_code == 200, r.text
    assert r.json() == {"experiment_id": "del-q1", "deleted_runs": 2, "deleted_project": project}
    for run_id in runs:
        assert client.get(f"/v1/runs/{run_id}").status_code == 404
    assert client.get("/v1/eval/experiments/del-q1/status").status_code == 404
    assert client.get("/v1/eval/experiments").json() == []
    assert svc.engine.store.scores("del-q1") == []
    assert not any(data.rglob("eval-del-q1"))
    assert client.get(f"/v1/projects/{project}").status_code == 404
    assert client.delete("/v1/eval/experiments/del-q1").status_code == 404


def test_delete_is_refused_while_another_experiment_analyses_the_runs(setup):
    client, _, _ = setup
    r = client.post(
        "/v1/eval/experiments",
        json={
            "template": "A-CAL",
            "experiment_id": "del-q8",
            # a derived analysis of the runs (no template of its own since D-079)
            "overrides": {"generation": "derived", "cases": ["R"], "source_experiments": ["del-q1"]},
        },
    )
    assert r.status_code == 201, r.text
    refused = client.delete("/v1/eval/experiments/del-q1")
    assert refused.status_code == 409 and refused.json()["code"] == "EXPERIMENT_IN_USE"
    assert "del-q8" in refused.json()["message"]
    assert len(_run_ids(client)) == 2  # nothing was deleted
    assert client.delete("/v1/eval/experiments/del-q8").status_code == 200
    assert client.delete("/v1/eval/experiments/del-q1").status_code == 200


def test_delete_is_refused_while_the_experiment_runs(setup):
    client, copilots, _ = setup
    engine = service_for(copilots).engine
    engine.set_status("del-q1", "running")
    engine._active.add("del-q1")
    try:
        r = client.delete("/v1/eval/experiments/del-q1")
        assert r.status_code == 409 and r.json()["code"] == "EXPERIMENT_STILL_RUNNING"
    finally:
        engine._active.discard("del-q1")
    assert len(_run_ids(client)) == 2


def test_cli_delete(setup, monkeypatch):
    from typer.testing import CliRunner

    from mal_copilot.cli import app
    from mal_copilot.config import get_settings

    _, _, data = setup
    monkeypatch.setenv("MALC_STORAGE_BACKEND", "local")
    monkeypatch.setenv("MALC_LOCAL_DATA_DIR", str(data))
    monkeypatch.setenv("MALC_LLM_PROVIDER", "fake")
    get_settings.cache_clear()
    try:
        r = CliRunner().invoke(app, ["eval", "delete", "del-q1"], input="n\n")
        assert r.exit_code != 0  # declined
        r = CliRunner().invoke(app, ["eval", "delete", "del-q1", "--yes"])
        assert r.exit_code == 0, r.output
        assert '"deleted_runs": 2' in r.output
    finally:
        get_settings.cache_clear()
