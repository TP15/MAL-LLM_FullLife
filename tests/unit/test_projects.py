"""D-049: projects group runs and their branches; evaluation experiments get their own project."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mal_copilot.api.app import create_app
from mal_copilot.config import Settings
from mal_copilot.lco.assembler import assemble
from mal_copilot.lco.branch import branch_run
from mal_copilot.lco.models import StageId
from mal_copilot.pipeline import build_copilots
from mal_copilot.projects import ProjectConflict, ProjectNotFound, ProjectStore, evaluation_project_id
from mal_copilot.storage.kv import MemoryKV
from tests.unit.helpers import add_decision, approve, make_ready

DSL, INST = StageId.DSL, StageId.INSTANCE


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        storage_backend="local",
        local_data_dir=str(tmp_path / "data"),
        llm_provider="fake",
        eval_synchronous=True,
    )
    copilots = build_copilots(settings)
    return TestClient(create_app(lambda: copilots))


def test_store_create_update_delete():
    store = ProjectStore(MemoryKV())
    p = store.create("  Hospital study ", "VPN cases")
    assert p.name == "Hospital study" and p.kind == "user" and store.exists(p.project_id)
    assert store.update(p.project_id, description="new").description == "new"
    with pytest.raises(ProjectConflict):
        store.create("again", project_id=p.project_id)
    store.delete(p.project_id)
    with pytest.raises(ProjectNotFound):
        store.get(p.project_id)
    assert store.ensure("eval-q1", "Evaluation Q1", "", "evaluation").kind == "evaluation"
    assert store.ensure("eval-q1", "other name", "", "evaluation").name == "Evaluation Q1"


def test_evaluation_project_ids_are_valid_and_distinct():
    assert evaluation_project_id("q1-test") == "eval-q1-test"
    assert evaluation_project_id("Q1") != evaluation_project_id("q1")
    assert evaluation_project_id("Q1").startswith("eval-q1-")


@pytest.mark.usefixtures("dummy_adapters")
def test_branch_stays_in_the_project_and_project_is_not_context(repo, blobs, settings, run_id):
    repo.set_project(run_id, "project-xyz")
    make_ready(repo, blobs, run_id, DSL, ["Host"])
    add_decision(repo, run_id, DSL, ["Host"], "Host is abstract")
    approve(repo, blobs, settings, run_id, DSL)
    branch = repo.get_run(branch_run(repo, blobs, run_id, DSL, "ann", "try another language"))
    assert branch.project_id == "project-xyz" and branch.forked_from is not None
    assert [r.run_id for r in repo.list_runs(project_id="project-xyz")] == [branch.run_id, run_id]
    assert repo.list_runs(project_id="") == []
    text = "".join(s.content for s in assemble(repo.get_run(run_id), blobs, INST, "t").sections)
    assert "project-xyz" not in text


def test_projects_api(client):
    created = client.post("/v1/projects", json={"name": "Hospital study", "description": "VPN incident"})
    assert created.status_code == 201
    pid = created.json()["project_id"]
    run = client.post("/v1/runs", data={"prompt": "Model a hospital network.", "project_id": pid}).json()
    loose = client.post("/v1/runs", data={"prompt": "Model a shop."}).json()
    assert client.post("/v1/runs", data={"prompt": "x", "project_id": "nope"}).status_code == 404

    listing = client.get("/v1/projects").json()
    entry = next(p for p in listing["projects"] if p["project_id"] == pid)
    assert entry["run_count"] == 1 and entry["branch_count"] == 0 and listing["unassigned"]["run_count"] == 1
    assert [r["run_id"] for r in client.get(f"/v1/runs?project={pid}").json()] == [run["run_id"]]
    assert [r["run_id"] for r in client.get("/v1/runs?project=none").json()] == [loose["run_id"]]

    assert client.delete(f"/v1/projects/{pid}").json()["code"] == "PROJECT_NOT_EMPTY"
    moved = client.put(f"/v1/runs/{loose['run_id']}/project", json={"project_id": pid})
    assert moved.json()["project_id"] == pid
    assert client.get(f"/v1/projects/{pid}").json()["run_count"] == 2
    renamed = client.patch(f"/v1/projects/{pid}", json={"name": "Hospital"}).json()
    assert renamed["name"] == "Hospital" and renamed["description"] == "VPN incident"
    for r in (run, loose):
        client.put(f"/v1/runs/{r['run_id']}/project", json={"project_id": None})
    assert client.delete(f"/v1/projects/{pid}").status_code == 204
    assert client.get(f"/v1/projects/{pid}").status_code == 404


def test_evaluation_runs_land_in_the_experiment_project(client):
    overrides = {"factors": {"provider": ["fake"], "pipeline": ["copilot"]}, "repetitions": 1, "judges": []}
    body = {"template": "A-SYN", "experiment_id": "q1-proj", "overrides": overrides}
    client.post("/v1/eval/experiments", json=body)
    client.post("/v1/eval/experiments/q1-proj/start", json={"pilot": False})
    project = client.get("/v1/projects/eval-q1-proj").json()
    assert project["kind"] == "evaluation" and project["run_count"] == 1
    run = client.get("/v1/runs?project=eval-q1-proj").json()[0]
    assert run["eval_tag"]["experiment_id"] == "q1-proj"


def test_experiment_in_a_user_project_over_the_api(client):
    """D-053: the project chosen in the header holds the runs; the list can be filtered by it."""
    pid = client.post("/v1/projects", json={"name": "Paper"}).json()["project_id"]
    overrides = {"factors": {"provider": ["fake"], "pipeline": ["copilot"]}, "repetitions": 1, "judges": []}
    body = {"template": "A-SYN", "experiment_id": "q1-user", "overrides": overrides, "project_id": pid}
    assert client.post("/v1/eval/experiments", json=body).json()["project_id"] == pid
    bad = client.post("/v1/eval/experiments", json=body | {"experiment_id": "x", "project_id": "nope"})
    assert bad.status_code == 404
    client.post("/v1/eval/experiments/q1-user/start", json={"pilot": False})
    assert client.get(f"/v1/projects/{pid}").json()["run_count"] == 1
    assert [x["id"] for x in client.get(f"/v1/eval/experiments?project={pid}").json()] == ["q1-user"]
    log = client.get("/v1/eval/experiments/q1-user/log")
    assert log.status_code == 200 and "unit started" in log.text
