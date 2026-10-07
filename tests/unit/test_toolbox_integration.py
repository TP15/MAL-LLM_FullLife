"""WP4b M4: toolbox analysis report, CLI and API."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from mal_copilot.analysis.report import AnalysisOptions, analyse_files
from mal_copilot.api.app import create_app
from mal_copilot.cli import app as cli
from mal_copilot.pipeline import analysis_request, build_copilots
from mal_copilot.stages.stage3_sim.config_schema import SimulationConfig
from tests.conftest import DEMO
from tests.unit.test_e2e_and_api import demo_settings

LANGUAGE = DEMO / "expected/language.mal"
MODEL = DEMO / "expected/instance_model.json"
CONFIG = DEMO / "expected/sim_config.json"
TARGET = "customer-db:exfiltrate"


def test_report_from_the_sim_config_matches_the_oracle(tmp_path: Path) -> None:
    config = SimulationConfig.model_validate_json(CONFIG.read_text())
    request = analysis_request(demo_settings(tmp_path), config)
    result, report = analyse_files(LANGUAGE.read_bytes(), "language.mal", MODEL.read_bytes(), request)
    assert result is not None and result.passed and report.analysis is not None
    assert (
        report.analysis.model_dump_json(indent=2) + "\n"
        == (DEMO / "expected/toolbox_analysis.json").read_text()
    )
    assert report.analysis.to_markdown() == (DEMO / "expected/toolbox_analysis.md").read_text()
    assert [(v.name, v.reached_targets) for v in report.analysis.variants] == [
        ("mfa_everywhere", [TARGET]),
        ("patched_db_server", [TARGET]),
    ]


def test_entry_points_default_to_entrypoint_tags() -> None:
    source = LANGUAGE.read_text().replace("| access\n", "| access @entrypoint\n", 1)
    _, report = analyse_files(
        source.encode(), "language.mal", MODEL.read_bytes(), AnalysisOptions().to_request(2)
    )
    assert report.analysis is not None
    assert report.analysis.entry_point_source == "entrypoint-tags"
    assert report.analysis.entry_points == ["office-lan:access"]


def test_missing_entry_points_and_targets_are_warned_about() -> None:
    _, report = analyse_files(
        LANGUAGE.read_bytes(), "language.mal", MODEL.read_bytes(), AnalysisOptions().to_request(2)
    )
    assert report.analysis is not None and report.analysis.reachability.reached_steps == 0
    assert [w.split(":")[0] for w in report.analysis.warnings] == ["no entry points", "no targets given"]
    assert "> **Warning:** no entry points" in report.analysis.to_markdown()


def test_invalid_model_has_no_analysis() -> None:
    model = json.loads(MODEL.read_text())
    model["assets"]["3"]["type"] = "Machine"
    _, report = analyse_files(
        LANGUAGE.read_bytes(), "language.mal", json.dumps(model).encode(), AnalysisOptions().to_request(2)
    )
    assert not report.passed and report.analysis is None
    assert [d.code for d in report.diagnostics] == ["TBX_ABSTRACT_TYPE"]


# ---- CLI ---------------------------------------------------------------------------------------

runner = CliRunner()


def test_cli_validate() -> None:
    ok = runner.invoke(cli, ["toolbox", "validate", str(LANGUAGE), str(MODEL)])
    assert ok.exit_code == 0 and "model is valid" in ok.output


def test_cli_validate_fails_with_exit_code(tmp_path: Path) -> None:
    model = json.loads(MODEL.read_text())
    model["assets"]["3"]["defenses"]["firewall"] = 1.0
    path = tmp_path / "model.json"
    path.write_text(json.dumps(model))
    bad = runner.invoke(cli, ["toolbox", "validate", str(LANGUAGE), str(path)])
    assert bad.exit_code == 1 and "TBX_UNKNOWN_DEFENSE" in bad.output


def test_cli_analyze_with_config_cut_and_defense(tmp_path: Path) -> None:
    args = ["toolbox", "analyze", str(LANGUAGE), str(MODEL), "--config", str(CONFIG), "--out", str(tmp_path)]
    args += ["--cut", "db-server.networks=office-lan", "--defense", "db-server:patched=on"]
    result = runner.invoke(cli, args)
    assert result.exit_code == 0, result.output
    data = json.loads((tmp_path / "toolbox_analysis.json").read_text())
    assert data["what_if"]["targets"][0]["reached"] is False
    assert "db-server:patched" in data["enabled_defenses"]
    assert (tmp_path / "toolbox_analysis.md").read_text() in result.output


def test_cli_paths() -> None:
    args = ["toolbox", "paths", str(LANGUAGE), str(MODEL), "office-lan:access", TARGET]
    result = runner.invoke(cli, args)
    assert result.exit_code == 0
    assert result.output.count("hops:") == 2 and "[unreachable]" in result.output  # login needs credentials


# ---- API ---------------------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    copilots = build_copilots(demo_settings(tmp_path))
    return TestClient(create_app(lambda: copilots))


def files(model: bytes | None = None) -> dict[str, tuple[str, bytes]]:
    return {
        "language": ("language.mal", LANGUAGE.read_bytes()),
        "model": ("model.json", model if model is not None else MODEL.read_bytes()),
    }


def test_api_validate(client: TestClient) -> None:
    assert client.post("/v1/toolbox/validate", files=files()).json() == {
        "passed": True,
        "diagnostics": [],
        "analysis": None,
    }
    body = client.post("/v1/toolbox/validate", files=files(b"[]")).json()
    assert not body["passed"] and body["diagnostics"][0]["code"] == "TBX_PARSE"


def test_api_analyze(client: TestClient) -> None:
    options = {
        "entry_points": ["office-lan:access"],
        "targets": [TARGET],
        "cuts": ["db-server.networks=office-lan"],
    }
    body = client.post("/v1/toolbox/analyze", files=files(), data={"options": json.dumps(options)}).json()
    assert body["analysis"]["target_findings"][0]["reached"] is True
    assert body["analysis"]["what_if"]["targets"][0]["reached"] is False


@pytest.mark.parametrize(
    "options",
    ['{"targets": ["customer-db:exfiltrat"]}', '{"cuts": ["nonsense"]}', "{not json", '{"targets": 3}'],
)
def test_api_analyze_rejects_bad_options(client: TestClient, options: str) -> None:
    assert client.post("/v1/toolbox/analyze", files=files(), data={"options": options}).status_code == 422


def test_cli_paths_reports_problems_without_traceback(tmp_path: Path) -> None:
    bad = tmp_path / "model.json"
    bad.write_text("[]")
    result = runner.invoke(cli, ["toolbox", "paths", str(LANGUAGE), str(bad), "office-lan:access", TARGET])
    assert result.exit_code == 1 and "TBX_PARSE" in result.output
    result = runner.invoke(cli, ["toolbox", "paths", str(LANGUAGE), str(MODEL), "office-lan:acess", TARGET])
    assert result.exit_code == 1 and "e.g. ['office-lan:access']" in result.output
    assert isinstance(result.exception, SystemExit)  # a clean exit, not a traceback


def test_run_analysis_ignores_configs_that_failed_validation(client: TestClient) -> None:
    run_id = client.post("/v1/runs", data={"prompt": (DEMO / "cti.md").read_text()}).json()["run_id"]
    client.post(f"/v1/runs/{run_id}/dsl/generate")
    client.post(f"/v1/runs/{run_id}/gates/dsl/approve", json={"actor": "analyst"})
    client.post(f"/v1/runs/{run_id}/instance/generate", json={"text": (DEMO / "system.md").read_text()})
    client.post(f"/v1/runs/{run_id}/gates/instance/approve", json={"actor": "analyst"})
    config = json.loads(CONFIG.read_text())
    config["targets"][0]["attack_step"] = "exfiltrat"  # fails SIM_UNKNOWN_STEP
    edit = client.post(f"/v1/runs/{run_id}/simulation/edit", json={"content": config}).json()
    assert not edit["passed"]
    response = client.get(f"/v1/runs/{run_id}/instance/analysis")
    assert response.status_code == 200
    analysis = response.json()["analysis"]
    assert analysis["targets"] == [] and analysis["entry_point_source"] == "entrypoint-tags"
