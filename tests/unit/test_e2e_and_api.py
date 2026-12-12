"""End-to-end case study (WP5 M9), WP2 walkthrough (M8) and HTTP API (WP3 M8 / WP4 M8)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mal_copilot.api.app import create_app
from mal_copilot.config import Settings
from mal_copilot.errors import InvalidTransition
from mal_copilot.lco import protocol
from mal_copilot.lco.assembler import assemble
from mal_copilot.lco.export import export_run, import_run
from mal_copilot.lco.models import ArtifactKind, StageId, StageStatus
from mal_copilot.llm.fake import FakeLLMClient
from mal_copilot.llm.ledger import LedgerLLMClient
from mal_copilot.pipeline import build_copilots, run_case
from mal_copilot.storage.local import MemoryDocumentStore
from mal_copilot.storage.repository import LCORepository
from tests.conftest import DEMO
from tests.unit.helpers import add_decision, approve, make_ready, register, validation


def demo_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        storage_backend="local",
        local_data_dir=str(tmp_path / "data"),  # type: ignore[call-arg]
        llm_provider="fake",
        fake_fixtures_dir=str(DEMO / "fixtures"),
    )


def test_offline_case_study_reproduces_expected_outputs(tmp_path: Path) -> None:
    copilots = build_copilots(demo_settings(tmp_path))
    out = run_case(copilots, DEMO, tmp_path / "out")
    names = ("report.md", "language.mal", "metrics.json", "sim_config.json", "instance_model.json")
    for name in names + ("toolbox_analysis.json", "toolbox_analysis.md"):
        assert (out / name).read_text() == (DEMO / "expected" / name).read_text(), name
    lco = copilots.repo.get_run(out.name)
    assert all(lco.status(s) == StageStatus.APPROVED for s in StageId)
    assert {e.purpose for e in lco.token_ledger} >= {
        "generation",
        "rationale",
        "digest",
        "inventory",
        "report",
    }
    # The report cites decisions from all three stages.
    report = (out / "report.md").read_text()
    assert "[instance]" in report and "[dsl]" in report and "[simulation]" in report


def test_case_study_replays_from_export(tmp_path: Path) -> None:
    copilots = build_copilots(demo_settings(tmp_path))
    run_id = run_case(copilots, DEMO, tmp_path / "out").name
    export = json.loads((tmp_path / "out" / run_id / "lco_export.json").read_text())
    other = build_copilots(demo_settings(tmp_path / "other"))
    import_run(other.repo, other.blobs, export)
    assert other.simulation.render_report(run_id) == copilots.simulation.render_report(run_id)


@pytest.mark.usefixtures("dummy_adapters")
def test_wp2_walkthrough(repo, blobs, settings, run_id) -> None:
    """WP2 M8: the full protocol story with the dummy adapter and a fake LLM."""
    ledger_llm = LedgerLLMClient(
        FakeLLMClient(
            script=[
                {
                    "intent_summary": "dsl ok",
                    "key_decision_ids": ["D-001"],
                    "open_question_ids": [],
                    "glossary_elements": [],
                }
            ]
        ),
        repo,
    )
    protocol.start_stage(repo, run_id, StageId.DSL, "u")
    v1 = register(repo, blobs, run_id, StageId.DSL, ["Host"])
    protocol.record_validation(repo, run_id, v1.artifact_id, validation(b'["Host"]', passed=False))
    v2 = make_ready(repo, blobs, run_id, StageId.DSL, ["Host", "Host.access", "assoc:Net"])
    for elements in (["Host"], ["Host.access"], ["assoc:Net"]):
        add_decision(repo, run_id, StageId.DSL, elements)
    from mal_copilot.lco.digest import DigestWriter

    protocol.approve(repo, blobs, run_id, StageId.DSL, "u", None, DigestWriter(ledger_llm, settings))
    protocol.start_stage(repo, run_id, StageId.INSTANCE, "u")
    text = assemble(repo.get_run(run_id), blobs, StageId.INSTANCE, "map").render()
    assert "artifact:dsl" in text and "digest:dsl" in text and all(f"D-00{i}" in text for i in (1, 2, 3))
    protocol.override(repo, run_id, StageId.DSL, "u", ["D-002"], "wrong")
    lco = repo.get_run(run_id)
    assert lco.status(StageId.INSTANCE) == StageStatus.STALE and lco.decision("D-002").status == "invalidated"
    text = assemble(lco, blobs, StageId.INSTANCE, "map").render()
    assert "D-002" not in text
    other = LCORepository(MemoryDocumentStore())
    import_run(other, blobs, export_run(repo, blobs, run_id))
    assert assemble(other.get_run(run_id), blobs, StageId.INSTANCE, "map").render() == text
    assert lco.latest_artifact(StageId.DSL, ArtifactKind.MAL_SOURCE).artifact_id == v2.artifact_id
    assert [e.purpose for e in lco.token_ledger] == ["digest"]


def test_derived_artifacts_allowed_after_simulation_approval(
    repo, blobs, settings, run_id, dummy_adapters
) -> None:
    for stage in StageId:
        make_ready(repo, blobs, run_id, stage, ["inst:a"])
        approve(repo, blobs, settings, run_id, stage)
    protocol.register_artifact(
        repo,
        blobs,
        run_id,
        StageId.SIMULATION,
        ArtifactKind.METRICS,
        b"{}",
        "application/json",
        "json",
        "copilot",
    )
    assert repo.get_run(run_id).status(StageId.SIMULATION) == StageStatus.APPROVED
    with pytest.raises(InvalidTransition):
        protocol.register_artifact(
            repo,
            blobs,
            run_id,
            StageId.INSTANCE,
            ArtifactKind.GAP_REPORT,
            b"{}",
            "application/json",
            "json",
            "copilot",
        )


# ---- API --------------------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    copilots = build_copilots(demo_settings(tmp_path))
    return TestClient(create_app(lambda: copilots))


def test_health(client: TestClient) -> None:
    assert client.get("/health").json()["status"] == "ok"


def test_legacy_generate_mal_contract(client: TestClient) -> None:
    response = client.post("/generate-mal", data={"prompt": (DEMO / "cti.md").read_text()})
    body = response.json()
    assert response.status_code == 200
    assert {"status", "mal_code", "compiler_status", "parsed_json"} <= set(body)
    assert body["status"] == "success" and body["compiler_status"] == "Compilation Successful"
    assert body["mal_code"] == (DEMO / "expected/language.mal").read_text()


def test_legacy_api_key_is_used_for_the_request(client: TestClient, monkeypatch) -> None:
    """The old frontend sends a Gemini key; it is used for that request only (WP3 M2)."""
    seen = {}

    def fake_build_llm(settings, repo=None, blobs=None):  # type: ignore[no-untyped-def]
        seen["provider"] = settings.llm_provider
        seen["key"] = settings.gemini_api_key.get_secret_value()
        return FakeLLMClient(fixtures_dir=DEMO / "fixtures")

    monkeypatch.setattr("mal_copilot.llm.factory.build_llm", fake_build_llm)
    response = client.post("/generate-mal", data={"prompt": "phishing", "api_key": "user-key"})
    assert response.status_code == 200 and seen == {"provider": "gemini", "key": "user-key"}


def test_api_full_flow(client: TestClient) -> None:
    run_id = client.post("/v1/runs", data={"prompt": (DEMO / "cti.md").read_text()}).json()["run_id"]
    assert client.post(f"/v1/runs/{run_id}/dsl/generate").json()["passed"]
    # Stage 2 before the stage-1 gate is a protocol violation -> 409.
    early = client.post(f"/v1/runs/{run_id}/instance/generate", json={"text": "x"})
    assert early.status_code == 409 and early.json()["code"] == "PREV_STAGE_NOT_APPROVED"
    assert client.post(f"/v1/runs/{run_id}/gates/dsl/approve", json={"actor": "analyst"}).status_code == 200
    assert client.get(f"/v1/runs/{run_id}/instance/analysis").status_code == 404  # no instance model yet
    system = (DEMO / "system.md").read_text()
    assert client.post(f"/v1/runs/{run_id}/instance/generate", json={"text": system}).json()["passed"]
    client.post(f"/v1/runs/{run_id}/gates/instance/approve", json={"actor": "analyst"})
    analysis = (DEMO / "analysis.md").read_text()
    assert client.post(f"/v1/runs/{run_id}/simulation/configure", json={"text": analysis}).json()["passed"]
    client.post(f"/v1/runs/{run_id}/gates/simulation/approve", json={"actor": "analyst"})
    toolbox = client.get(f"/v1/runs/{run_id}/instance/analysis").json()
    assert toolbox["passed"]
    assert toolbox["analysis"] == json.loads((DEMO / "expected/toolbox_analysis.json").read_text())
    assert "flat" in client.post(f"/v1/runs/{run_id}/simulation/run").json()
    assert client.post(f"/v1/runs/{run_id}/simulation/report").json()["passed"]
    report = client.get(f"/v1/runs/{run_id}/simulation/report").text
    assert report == (DEMO / "expected/report.md").read_text()
    # Study E5 (D-054): only the numbers, without explanations and linked decisions.
    plain = client.get(f"/v1/runs/{run_id}/simulation/report?links=false").text
    assert "decisions" not in plain.lower() and "D-0" not in plain and "## Summary" not in plain
    assert len(plain) < len(report) and "## Appendix A" in plain
    assert plain.split("## Appendix A")[1].split("## Appendix B")[0] in report  # same numbers
    # Gate times (UI spec §12): one row per gate event, measured from the last passing validation.
    times = client.get(f"/v1/runs/{run_id}/gate-times").json()
    assert [t["stage"] for t in times] == ["dsl", "instance", "simulation"]
    assert all(t["seconds"] is not None and t["seconds"] >= 0 for t in times)
    csv_text = client.get(f"/v1/runs/{run_id}/gate-times?format=csv").text
    assert csv_text.splitlines()[0] == "event_id,stage,action,actor,ready_at,decided_at,seconds"
    lco = client.get(f"/v1/runs/{run_id}").json()
    assert lco["stage_status"] == {"dsl": "approved", "instance": "approved", "simulation": "approved"}
    assert client.get("/v1/runs/does-not-exist").status_code == 404
