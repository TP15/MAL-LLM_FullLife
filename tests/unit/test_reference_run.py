"""Reference models of the lifecycle cases opened as ordinary runs (D-051)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from mal_copilot.api.app import create_app
from mal_copilot.pipeline import build_copilots
from tests.unit.test_prompt_transparency import _settings


def test_reference_model_opens_as_a_validated_run(tmp_path: Path) -> None:
    from mal_copilot.lco.models import StageId, StageStatus

    copilots = build_copilots(_settings(tmp_path))
    client = TestClient(create_app(lambda: copilots))
    for case in ("L1", "L2", "L3"):
        res = client.post(f"/v1/eval/cases/{case}/open-as-run", json={"actor": "Thomas"})
        assert res.status_code == 201, res.json()
        body = res.json()
        assert body["project_id"] == "reference-models"
        lco = copilots.repo.get_run(body["run_id"])
        assert all(lco.status(s) == StageStatus.APPROVED for s in StageId), case
        approvals = [g for g in lco.gate_events if g.action == "approve"]
        assert len(approvals) == 3 and all(g.actor == "Thomas" for g in approvals)
        assert copilots.simulation.metrics(body["run_id"]), case
        human = [d for d in lco.decisions if d.origin == "human_directed"]
        assert human and all(f"case {case}" in d.rationale for d in human)
    assert client.post("/v1/eval/cases/T1/open-as-run", json={"actor": "x"}).json()["code"] == (
        "NO_REFERENCE_MODEL"
    )
    assert client.post("/v1/eval/cases/NOPE/open-as-run", json={"actor": "x"}).status_code == 404
