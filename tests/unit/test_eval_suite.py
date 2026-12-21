"""D-080: the paper's evaluation in one go (``/v1/eval/suite``, ``mal-copilot eval suite``)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mal_copilot.api.app import create_app
from mal_copilot.config import Settings
from mal_copilot.evaluation.suite import PAPER_ORDER
from mal_copilot.pipeline import build_copilots

FAKE_STAGE1 = {
    "factors": {"provider": ["fake"]},
    "repetitions": 1,
    "judges": ["fake-a", "fake-b", "fake-c"],
}


def _settings(tmp_path: Path, synchronous: bool = True) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        storage_backend="local",
        local_data_dir=str(tmp_path / "data"),
        llm_provider="fake",
        eval_synchronous=synchronous,
    )


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    copilots = build_copilots(_settings(tmp_path))
    return TestClient(create_app(lambda: copilots))


def test_the_suite_covers_the_six_use_cases_in_protocol_order(client):
    templates = {t["id"] for t in client.get("/v1/eval/templates").json()}
    assert set(PAPER_ORDER) == templates
    assert PAPER_ORDER == ("A-CAL", "A-SYN", "A-ROLE", "A-SEM", "B-ADH", "B-OVR", "B-DOC", "B-DOC-OVR")
    assert client.get("/v1/eval/suite").json()["status"] == "idle"


def test_suite_without_credentials_is_rejected_before_anything_runs(client):
    r = client.post("/v1/eval/suite/start", json={})
    assert r.status_code == 422 and r.json()["code"] == "PROVIDER_NOT_CONFIGURED"
    assert client.get("/v1/eval/experiments").json() == []  # nothing created
    unknown = client.post("/v1/eval/suite/start", json={"templates": ["NOPE"]})
    assert unknown.json()["code"] == "UNKNOWN_TEMPLATE"


def test_suite_runs_in_protocol_order_and_skips_finished(client):
    # small offline variants created beforehand: the suite reuses the experiment with the template's ID
    for template in ("A-SYN", "A-ROLE"):
        client.post(
            "/v1/eval/experiments",
            json={"template": template, "experiment_id": template, "overrides": FAKE_STAGE1},
        )
    r = client.post("/v1/eval/suite/start", json={"templates": ["A-ROLE", "A-SYN"], "fake": True})
    assert r.status_code == 202
    suite = r.json()
    assert suite["status"] == "finished"
    assert [s["template"] for s in suite["steps"]] == ["A-SYN", "A-ROLE"]  # protocol order, not request order
    assert [s["outcome"] for s in suite["steps"]] == ["finished", "finished"]
    assert all(s["title"] for s in suite["steps"])
    for template in ("A-SYN", "A-ROLE"):
        status = client.get(f"/v1/eval/experiments/{template}/status").json()
        assert status["status"] == "finished"
        records = client.get(f"/v1/eval/experiments/{template}/results").json()["records"]
        assert {"compiler", "cost"} <= {r["scorer"] for r in records}  # the scorers ran too
    again = client.post("/v1/eval/suite/start", json={"templates": ["A-SYN"], "fake": True}).json()
    assert again["steps"][0]["outcome"] == "skipped"


def test_suite_creates_missing_experiments_offline_and_runs_pilots(client):
    r = client.post("/v1/eval/suite/start", json={"templates": ["A-CAL"], "fake": True, "pilot": True})
    suite = r.json()
    assert suite["status"] == "finished" and suite["pilot"] is True
    exp = client.get("/v1/eval/experiments/A-CAL/status").json()
    assert exp["judges"] == ["fake-a", "fake-b", "fake-c"]
    assert exp["status"] == "created" and exp["last_start_pilot"] is True  # a pilot leaves it startable


def test_background_suite_can_be_stopped(tmp_path):
    copilots = build_copilots(_settings(tmp_path, synchronous=False))
    client = TestClient(create_app(lambda: copilots))
    client.post(
        "/v1/eval/experiments",
        json={"template": "A-SYN", "experiment_id": "A-SYN", "overrides": FAKE_STAGE1},
    )
    started = client.post("/v1/eval/suite/start", json={"templates": ["A-SYN"], "fake": True})
    assert started.json()["status"] == "running"
    again = client.post("/v1/eval/suite/start", json={"templates": ["A-SYN"], "fake": True})
    assert again.status_code == 409
    for _ in range(400):
        if client.get("/v1/eval/suite").json()["status"] != "running":
            break
        time.sleep(0.05)
    assert client.get("/v1/eval/suite").json()["status"] == "finished"
    stopped = client.post("/v1/eval/suite/stop").json()
    assert stopped["status"] == "finished"  # stopping a finished suite changes nothing


def test_a_stop_request_ends_the_suite_before_the_next_use_case(tmp_path):
    from mal_copilot.api.eval_routes import service_for

    copilots = build_copilots(_settings(tmp_path))
    s = service_for(copilots)
    s.engine.create("A-SYN", FAKE_STAGE1, "A-SYN")
    s.engine.create("A-ROLE", FAKE_STAGE1, "A-ROLE")
    original = s.engine.run

    def run_then_stop(experiment_id, *args, **kwargs):
        doc = original(experiment_id, *args, **kwargs)
        s.suite.stop()  # as if the user pressed Stop while A-SYN was running
        return doc

    s.engine.run = run_then_stop  # type: ignore[method-assign]
    suite = s.suite_start(["A-SYN", "A-ROLE"], fake=True, background=False)
    assert suite["status"] == "stopped"
    assert [x["outcome"] for x in suite["steps"]] == ["finished", "pending"]
    assert s.engine.get("A-ROLE").status == "created"
