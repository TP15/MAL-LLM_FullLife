"""D-063: deleting a run removes its document and blobs; branches stay; evaluation runs are refused."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mal_copilot.api.app import create_app
from mal_copilot.config import Settings
from mal_copilot.errors import RunDeleteRefused, RunNotFound
from mal_copilot.lco.branch import branch_run
from mal_copilot.lco.export import export_run
from mal_copilot.lco.models import EvalTag, StageId, UserIntent, utcnow
from mal_copilot.pipeline import build_copilots
from mal_copilot.storage.local import LocalBlobStore, LocalDocumentStore, MemoryDocumentStore
from mal_copilot.storage.repository import LCORepository
from tests.unit.helpers import add_decision, approve, make_ready

DSL = StageId.DSL


def _blob_files(blobs: LocalBlobStore, run_id: str) -> list[Path]:
    return [p for p in (blobs.root / "runs" / run_id).rglob("*") if p.is_file()]


@pytest.mark.usefixtures("dummy_adapters")
def test_delete_removes_the_run_and_its_blobs_and_keeps_the_branch(repo, blobs, settings, run_id):
    make_ready(repo, blobs, run_id, DSL, ["Host"])
    add_decision(repo, run_id, DSL, ["Host"], "Host is abstract")
    approve(repo, blobs, settings, run_id, DSL)
    branch = branch_run(repo, blobs, run_id, DSL, "ann", "try another language")
    assert _blob_files(blobs, run_id)

    repo.delete_run(run_id, blobs)

    with pytest.raises(RunNotFound):
        repo.get_run(run_id)
    assert _blob_files(blobs, run_id) == []
    export_run(repo, blobs, branch, True)  # every blob of the branch is still readable
    [summary] = repo.list_runs()
    assert summary.run_id == branch and summary.parent_deleted
    with pytest.raises(RunNotFound):
        repo.delete_run(run_id, blobs)


def test_runs_of_an_evaluation_experiment_are_refused(repo, blobs, run_id):
    tag = EvalTag(experiment_id="q1", case_id="L1", condition_id="full", repetition=1, unit_id="u1")
    repo.set_eval_settings(run_id, "full", tag)
    with pytest.raises(RunDeleteRefused):
        repo.delete_run(run_id, blobs)
    assert repo.get_run(run_id).run_id == run_id


@pytest.mark.parametrize("backend", ["memory", "local"])
def test_document_stores_delete(tmp_path: Path, backend: str) -> None:
    docs = MemoryDocumentStore() if backend == "memory" else LocalDocumentStore(tmp_path)
    repo = LCORepository(docs)
    kept = repo.create_run(UserIntent(text="kept", created_at=utcnow()))
    gone = repo.create_run(UserIntent(text="gone", created_at=utcnow()))
    repo.delete_run(gone, LocalBlobStore(tmp_path / "blobs"))
    assert docs.list_ids() == [kept] and docs.read(gone) is None
    docs.delete(gone)  # a missing document is not an error


def test_delete_api(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        storage_backend="local",
        local_data_dir=str(tmp_path / "data"),
        llm_provider="fake",
    )
    copilots = build_copilots(settings)
    client = TestClient(create_app(lambda: copilots))
    run = client.post("/v1/runs", data={"prompt": "Model a shop."}).json()["run_id"]
    other = client.post("/v1/runs", data={"prompt": "Model a bank."}).json()["run_id"]

    assert client.delete(f"/v1/runs/{run}").status_code == 204
    assert client.get(f"/v1/runs/{run}").status_code == 404
    assert client.delete(f"/v1/runs/{run}").status_code == 404
    assert [r["run_id"] for r in client.get("/v1/runs").json()] == [other]

    tag = EvalTag(experiment_id="q1", case_id="L1", condition_id="full", repetition=1, unit_id="u1")
    copilots.repo.set_eval_settings(other, "full", tag)
    refused = client.delete(f"/v1/runs/{other}")
    assert refused.status_code == 409 and refused.json()["code"] == "RUN_IN_EXPERIMENT"
