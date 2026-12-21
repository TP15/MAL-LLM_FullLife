"""WP7 M9: /v1/eval endpoints and the ``mal-copilot eval`` CLI with the fake provider."""

from __future__ import annotations

import io
import json
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from mal_copilot.api.app import create_app
from mal_copilot.config import Settings
from mal_copilot.pipeline import build_copilots

FAKE = {
    "factors": {"provider": ["fake"], "pipeline": ["copilot", "baseline"]},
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


def test_cases_templates_and_providers(client):
    cases = client.get("/v1/eval/cases").json()
    assert {"R", "T1", "L1"} <= {c["id"] for c in cases}
    r = next(c for c in cases if c["id"] == "R")
    assert "A-SYN" in r["used_by"] and r["kind"] == "stage1_requirements"
    detail = client.get("/v1/eval/cases/R").json()
    assert any(f["name"] == "catalogue" for f in detail["files"])
    text = client.get("/v1/eval/cases/R/files/prompt").text
    assert "IR-2025-0427" in text or len(text) > 100
    assert client.get("/v1/eval/cases/NOPE").json()["code"] == "UNKNOWN_CASE"
    assert (
        len(client.get("/v1/eval/templates").json()) == 8
    )  # six use cases (D-079) + B-DOC, B-DOC-OVR (D-085)
    providers = client.get("/v1/eval/providers", headers={"X-Eval-Key-Openai": "sk-test"}).json()
    assert providers["fake"] is True and providers["openai"] is True


def test_every_case_is_described_and_its_files_exist():
    from mal_copilot.evaluation.cases import CaseRegistry

    for case in CaseRegistry().all():
        assert case.spec.purpose.strip(), case.id
        assert case.spec.sources, case.id
        names = {f["name"] for f in case.files()}
        for f in case.files():
            assert f["size_bytes"], (case.id, f["name"])  # the file exists and is not empty
            assert f["note"], (case.id, f["name"])  # every downloadable file is explained
        for src in case.spec.sources:
            assert set(src.files) <= names, (case.id, src.title)
        assert set(case.spec.file_notes) <= names | {"probes"}, case.id


def test_case_downloads(client):
    detail = client.get("/v1/eval/cases/L2").json()
    assert detail["purpose"] and detail["sources"]
    assert {f["role"] for f in detail["files"]} == {"input", "reference", "probes"}

    one = client.get("/v1/eval/cases/L2/download/cti")
    assert one.status_code == 200
    assert one.headers["content-disposition"] == 'attachment; filename="L2_cti.md"'
    assert one.text.startswith("Incident report")

    folder = client.get("/v1/eval/cases/T1/download/expert_er2025")
    assert folder.headers["content-type"] == "application/zip"
    members = zipfile.ZipFile(io.BytesIO(folder.content)).namelist()
    assert members and all(n.startswith("T1/references/expert_er2025/") for n in members)

    whole = client.get("/v1/eval/cases/L2/download")
    names = zipfile.ZipFile(io.BytesIO(whole.content)).namelist()
    assert "L2/README.md" in names and "L2/case.yaml" in names and "L2/probes.yaml" in names
    assert "L2/inputs/cti.md" in names and "L2/references/language.mal" in names
    assert not any("/fixtures/" in n for n in names)  # fake-provider answers are not documents
    readme = zipfile.ZipFile(io.BytesIO(whole.content)).read("L2/README.md").decode()
    assert "## Purpose" in readme and "## Sources" in readme

    assert client.get("/v1/eval/cases/L2/download/../../x").status_code == 404
    assert client.get("/v1/eval/cases/L2/download/nope").json()["code"] == "UNKNOWN_FILE"


def test_experiment_lifecycle_over_the_api(client):
    r = client.post(
        "/v1/eval/experiments", json={"template": "A-SYN", "experiment_id": "api-q1", "overrides": FAKE}
    )
    assert r.status_code == 201 and r.json()["status"] == "created"
    assert (
        client.post("/v1/eval/experiments", json={"template": "A-SYN", "experiment_id": "api-q1"}).status_code
        == 409
    )
    dry = client.post("/v1/eval/experiments/api-q1/dry-run").json()
    assert dry["units"] == 2 and dry["per_provider"]["fake"]["runs"] == 2
    started = client.post("/v1/eval/experiments/api-q1/start", json={"pilot": False})
    assert started.status_code == 202 and started.json()["status"] == "finished"
    status = client.get("/v1/eval/experiments/api-q1/status").json()
    assert status["units"] == {"done": 1, "failed_validation": 1} and status["unit_list"][0]["run_id"]
    table = client.get("/v1/eval/experiments/api-q1/results", params={"table": "A"}).json()
    assert table["rows"][0][0] == "Base-LLM (ER 2025)"
    tex = client.get("/v1/eval/experiments/api-q1/results", params={"table": "A", "format": "tex"})
    assert tex.headers["content-type"].startswith("application/x-tex") and "\\toprule" in tex.text
    records = client.get("/v1/eval/experiments/api-q1/results").json()["records"]
    assert {r["scorer"] for r in records} == {"compiler", "requirements", "legacy_defects", "cost"}
    judges = client.get("/v1/eval/experiments/api-q1/judges").json()
    assert "requirement_present" in judges["agreement"]
    rescore = client.post("/v1/eval/experiments/api-q1/score", json={"offline": True, "force": True}).json()
    assert rescore["errors"] == 0 and rescore["records"] > 0
    z = client.get("/v1/eval/experiments/api-q1/export")
    assert z.headers["content-type"] == "application/zip"
    assert "api-q1/manifest.json" in zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    # streamed (D-083): no Content-Length, so Cloud Run's 32 MiB limit for buffered responses does not apply
    assert "content-length" not in z.headers
    assert z.headers["content-disposition"] == 'attachment; filename="api-q1.zip"'
    assert client.get("/v1/eval/experiments/nope/export").status_code == 404
    listed = client.get("/v1/eval/experiments").json()
    assert [e["id"] for e in listed] == ["api-q1"]
    # the evaluation run is an ordinary run with its tag (the UI shows it read-only)
    run = client.get(f"/v1/runs/{status['unit_list'][0]['run_id']}").json()
    assert json.dumps(run).count("api-q1") >= 1


def test_start_without_credentials_is_rejected(client):
    client.post(
        "/v1/eval/experiments",
        json={
            "template": "A-SEM",
            "experiment_id": "real",
            "overrides": {"factors": {"provider": ["openai"]}, "judges": []},
        },
    )
    r = client.post("/v1/eval/experiments/real/start")
    assert r.status_code == 422 and r.json()["code"] == "PROVIDER_NOT_CONFIGURED"
    assert client.get("/v1/eval/experiments/nope/status").status_code == 404


def test_background_start_pause_and_cancel(tmp_path):
    copilots = build_copilots(_settings(tmp_path, synchronous=False))
    client = TestClient(create_app(lambda: copilots))
    client.post("/v1/eval/experiments", json={"template": "A-SYN", "experiment_id": "bg", "overrides": FAKE})
    assert client.post("/v1/eval/experiments/bg/start").json()["status"] == "running"
    for _ in range(200):
        if client.get("/v1/eval/experiments/bg/status").json()["status"] != "running":
            break
        time.sleep(0.05)
    assert client.get("/v1/eval/experiments/bg/status").json()["status"] == "finished"
    assert client.post("/v1/eval/experiments/bg/cancel").json()["status"] == "cancelled"


def test_cli_run_pilot_table_export(tmp_path, monkeypatch):
    from mal_copilot.cli import app
    from mal_copilot.config import get_settings

    monkeypatch.setenv("MALC_STORAGE_BACKEND", "local")
    monkeypatch.setenv("MALC_LOCAL_DATA_DIR", str(tmp_path / "cli"))
    monkeypatch.setenv("MALC_LLM_PROVIDER", "fake")
    get_settings.cache_clear()
    runner = CliRunner()
    r = runner.invoke(app, ["eval", "run", "A-SYN", "--pilot", "--fake"])
    assert r.exit_code == 0, r.output
    assert '"done": 1' in r.output and '"failed_validation": 1' in r.output
    r = runner.invoke(app, ["eval", "dry-run", "A-SYN"])
    assert r.exit_code == 0 and "pilot ledger" in r.output
    r = runner.invoke(app, ["eval", "table", "A-SYN", "--table", "A", "--format", "csv"])
    assert r.exit_code == 0 and r.output.startswith("Method,Compiles 1st attempt,Syntax errors")
    r = runner.invoke(app, ["eval", "export", "A-SYN", "--out", str(tmp_path / "q1.zip")])
    assert r.exit_code == 0 and (tmp_path / "q1.zip").exists()
    r = runner.invoke(app, ["eval", "list"])
    assert r.exit_code == 0 and '"B-OVR"' in r.output
    get_settings.cache_clear()
