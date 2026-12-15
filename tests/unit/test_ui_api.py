"""Backend endpoints for the web UI (UI spec §5, §7, §9, §10; D-029, D-030, D-031)."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from mal_copilot.api.app import create_app
from mal_copilot.config import Settings
from mal_copilot.llm.fake import FakeLLMClient
from mal_copilot.pipeline import build_copilots
from tests.conftest import DEMO
from tests.unit.test_e2e_and_api import demo_settings

ACTOR = {"actor": "supervisor"}
FAKE = {"X-LLM-Provider": "fake", "X-LLM-Model": "fake-main", "X-LLM-Light-Model": "fake-cheap"}


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    copilots = build_copilots(demo_settings(tmp_path))
    return TestClient(create_app(lambda: copilots))


def new_run(client: TestClient, name: str | None = "demo-webshop") -> str:
    data = {"prompt": (DEMO / "cti.md").read_text()}
    if name:
        data["name"] = name
    run_id: str = client.post("/v1/runs", data=data).json()["run_id"]
    return run_id


def through_stage_2(client: TestClient) -> str:
    run_id = new_run(client)
    assert client.post(f"/v1/runs/{run_id}/dsl/generate", headers=FAKE).json()["passed"]
    client.post(f"/v1/runs/{run_id}/gates/dsl/approve", json=ACTOR, headers=FAKE)
    system = {"text": (DEMO / "system.md").read_text()}
    assert client.post(f"/v1/runs/{run_id}/instance/generate", json=system, headers=FAKE).json()["passed"]
    client.post(f"/v1/runs/{run_id}/gates/instance/approve", json=ACTOR, headers=FAKE)
    return run_id


# ---- models and keys (§5, §10) ---------------------------------------------------------------


def test_model_catalogue_lists_three_providers_and_the_demo(client: TestClient) -> None:
    body = client.get("/v1/llm/models").json()
    assert [p["id"] for p in body["providers"]] == ["gemini", "openai", "anthropic", "fake"]
    assert body["default"]["provider"] == "fake" and body["client_selection"] is True
    assert all(p["models"] for p in body["providers"])
    assert "api_key" not in json.dumps(body).lower().replace("key_help_url", "")


def test_key_check_with_the_demo_provider(client: TestClient) -> None:
    body = client.post("/v1/llm/check", headers=FAKE).json()
    assert body["ok"] and body["provider"] == "fake"


@pytest.mark.parametrize(
    "headers",
    [{"X-LLM-Provider": "mistral"}, {"X-LLM-Provider": "gemini", "X-LLM-Model": "gemini-0-unknown"}],
)
def test_selection_outside_the_allow_list_is_rejected(client: TestClient, headers: dict[str, str]) -> None:
    response = client.post("/v1/llm/check", headers=headers)
    assert response.status_code == 422 and response.json()["code"] == "LLM_SELECTION_REJECTED"


def test_allow_list_comes_from_settings(tmp_path: Path) -> None:
    settings = demo_settings(tmp_path).model_copy(update={"llm_allowed_models": {"openai": ["gpt-x"]}})
    client = TestClient(create_app(lambda: build_copilots(settings)))
    openai = next(p for p in client.get("/v1/llm/models").json()["providers"] if p["id"] == "openai")
    assert openai["models"] == ["gpt-x"]


def test_newest_models_are_offered_next_to_the_defaults(client: TestClient) -> None:
    providers = {p["id"]: p for p in client.get("/v1/llm/models").json()["providers"]}
    openai = providers["openai"]
    assert openai["models"][:2] == [openai["default_main"], openai["default_light"]]  # defaults unchanged
    assert {"gpt-6.3-astra", "gpt-6.2-sol"} <= set(openai["models"])
    assert {"gemini-4-carbon", "gemini-4-hydrogen"} <= set(providers["gemini"]["models"])
    assert {"claude-fable-5-2", "claude-haiku-5-5"} <= set(providers["anthropic"]["models"])


def test_replay_mode_can_be_switched_on_without_a_fake_server(tmp_path: Path) -> None:
    """D-057: a server started with a real provider still offers the recorded replay sets."""
    live = {"llm_provider": "gemini", "gemini_use_vertex": False, "fake_fixtures_dir": None}
    settings = demo_settings(tmp_path).model_copy(update=live)
    copilots = build_copilots(settings)
    client = TestClient(create_app(lambda: copilots))
    fake = {p["id"]: p for p in client.get("/v1/llm/models").json()["providers"]}["fake"]
    assert fake["models"] == ["replay:e5-study", "replay:demo"]
    assert fake["default_main"] == fake["default_light"] == "replay:e5-study"
    # the server's own fixtures exist only when it was started in fake mode
    rejected = client.post("/v1/llm/check", headers=FAKE)
    assert rejected.status_code == 422
    replay = {"X-LLM-Provider": "fake", "X-LLM-Model": "replay:demo", "X-LLM-Light-Model": "replay:demo"}
    run_id = new_run(client)
    assert client.post(f"/v1/runs/{run_id}/dsl/generate", headers=replay).json()["passed"]
    ledger = client.get(f"/v1/runs/{run_id}").json()["token_ledger"]
    assert ledger and {e["provider"] for e in ledger} == {"fake"}
    # a client never names a directory, only a set
    bad = {"X-LLM-Provider": "fake", "X-LLM-Model": "replay:../../etc"}
    assert client.post("/v1/llm/check", headers=bad).status_code == 422


def test_client_key_is_used_for_the_request_only(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_build_llm(settings: Settings, repo: Any = None, blobs: Any = None) -> FakeLLMClient:
        seen.update(
            provider=settings.llm_provider,
            model=settings.main_model(),
            key=settings.anthropic_api_key.get_secret_value() if settings.anthropic_api_key else None,
            recording=settings.record_fixtures_dir,
        )
        return FakeLLMClient(fixtures_dir=DEMO / "fixtures")

    monkeypatch.setattr("mal_copilot.llm.factory.build_llm", fake_build_llm)
    run_id = new_run(client)
    headers = {"X-LLM-Provider": "anthropic", "X-LLM-Api-Key": "sk-secret-123"}
    assert client.post(f"/v1/runs/{run_id}/dsl/generate", headers=headers).status_code == 200
    assert seen == {
        "provider": "anthropic",
        "model": "claude-opus-5-5",
        "key": "sk-secret-123",
        "recording": None,
    }
    export = client.get(f"/v1/runs/{run_id}/export").text
    assert "sk-secret-123" not in export  # never in the LCO, the ledger or a blob


def test_key_is_redacted_from_unexpected_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    copilots = build_copilots(demo_settings(tmp_path))
    client = TestClient(create_app(lambda: copilots), raise_server_exceptions=False)

    def boom(*_: Any, **__: Any) -> Any:
        raise RuntimeError("request with key sk-secret-123 failed")

    monkeypatch.setattr("mal_copilot.stages.stage1_dsl.service.Stage1Service.generate", boom)
    run_id = new_run(client)
    headers = {**FAKE, "X-LLM-Api-Key": "sk-secret-123"}
    response = client.post(f"/v1/runs/{run_id}/dsl/generate", headers=headers)
    assert response.status_code == 500 and response.json()["code"] == "INTERNAL_ERROR"
    assert "sk-secret-123" not in response.text and "***" in response.json()["message"]


# ---- runs, artifacts, ledger, export (§4.3, §8, §9) ----------------------------------------


def test_errors_have_code_message_details(client: TestClient) -> None:
    body = client.get("/v1/runs/does-not-exist").json()
    assert set(body) == {"code", "message", "details"} and body["code"] == "RUN_NOT_FOUND"
    body = client.post("/v1/runs/x/dsl/refine", json={}).json()
    assert body["code"] == "INVALID_REQUEST" and body["details"]


def test_runs_list_shows_name_tokens_and_activity(client: TestClient) -> None:
    run_id = new_run(client)
    client.post(f"/v1/runs/{run_id}/dsl/generate", headers=FAKE)
    summary = next(r for r in client.get("/v1/runs").json() if r["run_id"] == run_id)
    assert summary["name"] == "demo-webshop" and summary["total_tokens"] > 0
    assert summary["last_activity"] >= summary["created_at"]
    assert client.get(f"/v1/runs/{run_id}").json()["name"] == "demo-webshop"


def test_artifact_content_ledger_and_context(client: TestClient) -> None:
    run_id = through_stage_2(client)
    lco = client.get(f"/v1/runs/{run_id}").json()
    source = next(a for a in lco["artifacts"] if a["kind"] == "mal_source")
    content = client.get(f"/v1/runs/{run_id}/artifacts/{source['artifact_id']}/content")
    assert content.status_code == 200 and content.text.startswith("#id:")
    assert client.get(f"/v1/runs/{run_id}/artifacts/nope/content").status_code == 404
    ledger = client.get(f"/v1/runs/{run_id}/ledger").json()
    assert ledger and {"stage", "purpose", "provider", "model"} <= set(ledger[0])
    csv = client.get(f"/v1/runs/{run_id}/ledger?format=csv")
    assert csv.headers["content-type"].startswith("text/csv") and "purpose" in csv.text.splitlines()[0]
    context = client.get(f"/v1/runs/{run_id}/context", params={"stage": "simulation", "task": "x"}).json()
    assert context["total_est_tokens"] > 0 and {s["tier"] for s in context["sections"]} >= {0, 1}


def test_handoff_package_is_a_zip(client: TestClient) -> None:
    run_id = through_stage_2(client)
    response = client.get(f"/v1/runs/{run_id}/handoff/dsl")
    names = set(zipfile.ZipFile(io.BytesIO(response.content)).namelist())
    assert {"language.mal", "mal.json", "digest.json", "decisions.json", "glossary.json"} <= names


def test_export_import_round_trip(client: TestClient, tmp_path: Path) -> None:
    run_id = through_stage_2(client)
    exported = client.get(f"/v1/runs/{run_id}/export").content
    other = TestClient(create_app(lambda: build_copilots(demo_settings(tmp_path / "other"))))
    files = {"file": ("export.json", exported, "application/json")}
    assert other.post("/v1/runs/import", files=files).json()["run_id"] == run_id
    assert other.get(f"/v1/runs/{run_id}").json()["stage_status"]["instance"] == "approved"
    assert (
        other.post("/v1/runs/import", files={"file": ("x.json", b"{nope", "application/json")}).status_code
        == 422
    )


# ---- gates (§7) ------------------------------------------------------------------------------


def test_gate_checklist_follows_the_protocol(client: TestClient) -> None:
    run_id = new_run(client)
    gate = client.get(f"/v1/runs/{run_id}/gates/dsl").json()
    assert not gate["can_approve"] and gate["conditions"][0] == {
        "id": "artifact",
        "label": "Primary artifact exists",
        "status": "fail",
        "required": True,
        "reason": "Nothing generated yet",
    }
    later = client.get(f"/v1/runs/{run_id}/gates/instance").json()
    assert later["conditions"][0]["id"] == "previous_approved" and later["conditions"][0]["status"] == "fail"

    client.post(f"/v1/runs/{run_id}/dsl/generate", headers=FAKE)
    gate = client.get(f"/v1/runs/{run_id}/gates/dsl").json()
    states = {c["id"]: c["status"] for c in gate["conditions"]}
    assert gate["can_approve"] and states["validated"] == "ok" and states["hash_bound"] == "ok"
    assert states["digest"] == "pending" and gate["active_decision_ids"]

    client.post(f"/v1/runs/{run_id}/gates/dsl/approve", json=ACTOR, headers=FAKE)
    gate = client.get(f"/v1/runs/{run_id}/gates/dsl").json()
    assert gate["status"] == "approved" and gate["can_reopen"] and gate["digest"] is not None
    digest = client.post(f"/v1/runs/{run_id}/gates/dsl/regenerate-digest", headers=FAKE).json()
    assert digest["seq"] == 2


def test_gate_names_stages_that_become_stale(client: TestClient) -> None:
    run_id = through_stage_2(client)
    gate = client.get(f"/v1/runs/{run_id}/gates/dsl").json()
    assert gate["stale_on_override_or_reopen"] == ["instance"]


# ---- simulation (§6.3, §6.4) -----------------------------------------------------------------


def test_simulation_generate_status_and_metrics(client: TestClient) -> None:
    run_id = through_stage_2(client)
    assert client.get(f"/v1/runs/{run_id}/simulation/status").json()["state"] == "not_run"
    analysis = {"text": (DEMO / "analysis.md").read_text()}
    assert client.post(f"/v1/runs/{run_id}/simulation/generate", json=analysis, headers=FAKE).json()["passed"]
    client.post(f"/v1/runs/{run_id}/gates/simulation/approve", json=ACTOR, headers=FAKE)
    client.post(f"/v1/runs/{run_id}/simulation/run", headers=FAKE)
    status = client.get(f"/v1/runs/{run_id}/simulation/status").json()
    assert status["state"] == "done" and status["config_approved"] and status["sim_results"]
    body = client.get(f"/v1/runs/{run_id}/simulation/metrics").json()
    paths = body["findings"]["inst:customer-db.exfiltrate"]["paths"]
    assert body["metrics"]["variants"]["baseline"] and paths and "decisions" in paths[0]
    trace = client.get(f"/v1/runs/{run_id}/simulation/trace?variant=baseline&iteration=3").json()
    assert trace["iteration"] == 3 and trace["attackers"] and trace["combined"]["steps"]
    assert client.get(f"/v1/runs/{run_id}/simulation/trace?iteration=-1").status_code == 422
    client.post(f"/v1/runs/{run_id}/simulation/report", headers=FAKE)
    report = client.get(f"/v1/runs/{run_id}/simulation/status").json()["report"]
    assert report["validation"]["passed"]


# ---- static UI (D-030) -----------------------------------------------------------------------


def test_frontend_is_served_with_spa_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>ui</html>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("outside")
    monkeypatch.setenv("MALC_FRONTEND_DIST", str(dist))
    from mal_copilot.config import get_settings

    get_settings.cache_clear()
    try:
        copilots = build_copilots(demo_settings(tmp_path))
        client = TestClient(create_app(lambda: copilots))
        assert client.get("/").text == "<html>ui</html>"
        assert client.get("/runs/abc/dsl").text == "<html>ui</html>"  # client-side route
        js = client.get("/assets/app.js")
        assert js.text == "console.log(1)" and "immutable" in js.headers["cache-control"]
        assert client.get("/../secret.txt").text == "<html>ui</html>"
        assert client.get("/v1/nothing").status_code == 404
        assert client.get("/health").json()["status"] == "ok"
    finally:
        get_settings.cache_clear()


def test_gate_explains_why_an_overridden_stage_cannot_be_approved(client: TestClient) -> None:
    run_id = through_stage_2(client)
    gate = client.get(f"/v1/runs/{run_id}/gates/instance").json()
    body = {"actor": "supervisor", "decision_ids": gate["active_decision_ids"][:1], "reason": "wrong mapping"}
    assert client.post(f"/v1/runs/{run_id}/gates/instance/override", json=body).status_code == 200
    gate = client.get(f"/v1/runs/{run_id}/gates/instance").json()
    ready = next(c for c in gate["conditions"] if c["id"] == "ready")
    assert not gate["can_approve"] and ready["status"] == "fail" and "new version" in ready["reason"]
    assert client.get(f"/v1/runs/{run_id}/gates/simulation").json()["status"] == "not_started"


def test_server_starts_without_server_side_llm_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deployment where every user brings an own key (no Vertex AI, no server key): the API must
    still answer, and only an LLM call without a key fails, with a hint for the user."""
    settings = demo_settings(tmp_path).model_copy(
        update={"llm_provider": "gemini", "gemini_use_vertex": False, "gemini_api_key": None}
    )
    client = TestClient(create_app(lambda: build_copilots(settings)))
    models = client.get("/v1/llm/models")
    assert models.status_code == 200
    gemini = next(p for p in models.json()["providers"] if p["id"] == "gemini")
    assert gemini["server_credentials"] is False  # the UI then asks for a key
    assert client.get("/v1/runs").status_code == 200
    run_id = new_run(client)
    response = client.post(f"/v1/runs/{run_id}/dsl/generate")
    assert response.status_code == 422 and response.json()["code"] == "LLM_NOT_CONFIGURED"
    assert "settings" in response.json()["message"]
    check = client.post("/v1/llm/check", headers={"X-LLM-Provider": "gemini"}).json()
    assert check["ok"] is False and "no API key" in check["message"]

    seen: dict[str, Any] = {}

    def fake_build_llm(s: Settings, repo: Any = None, blobs: Any = None) -> FakeLLMClient:
        seen["key"] = s.gemini_api_key.get_secret_value() if s.gemini_api_key else None
        return FakeLLMClient(fixtures_dir=DEMO / "fixtures")

    monkeypatch.setattr("mal_copilot.llm.factory.build_llm", fake_build_llm)
    headers = {"X-LLM-Provider": "gemini", "X-LLM-Api-Key": "AIza-user-key"}
    assert client.post(f"/v1/runs/{run_id}/dsl/generate", headers=headers).status_code == 200
    assert seen["key"] == "AIza-user-key"


def test_google_cloud_errors_are_not_reported_as_llm_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from google.api_core.exceptions import Forbidden

    copilots = build_copilots(demo_settings(tmp_path))
    client = TestClient(create_app(lambda: copilots), raise_server_exceptions=False)

    def denied(*_: Any, **__: Any) -> Any:
        raise Forbidden("does not have storage.objects.list access to the Google Cloud Storage bucket")

    monkeypatch.setattr(copilots.repo, "list_runs", denied)
    body = client.get("/v1/runs").json()
    assert body["code"] == "GOOGLE_CLOUD_ERROR" and "storage.objects.list" in body["message"]


def test_supervisor_answers_an_open_question(client: TestClient) -> None:
    run_id = new_run(client)
    client.post(f"/v1/runs/{run_id}/dsl/generate", headers=FAKE)
    question = client.get(f"/v1/runs/{run_id}").json()["open_questions"][0]
    url = f"/v1/runs/{run_id}/questions/{question['question_id']}/answer"
    assert client.post(url, json={"actor": " ", "resolution": "yes"}).json()["code"] == "ACTOR_REQUIRED"
    body = client.post(url, json={"actor": "ann", "resolution": "Use placeholder TTCs."}).json()
    assert body["status"] == "resolved" and body["resolved_by"] == "ann" and body["resolved_at"]
    again = client.post(url, json={"actor": "ann", "resolution": "other"})
    assert again.status_code == 409 and again.json()["code"] == "QUESTION_RESOLVED"
    stored = client.get(f"/v1/runs/{run_id}").json()["open_questions"][0]
    assert stored["resolution"] == "Use placeholder TTCs."


def test_supervisor_dismisses_and_restores_a_question(client: TestClient) -> None:
    """D-078: a question marked as not relevant reaches no copilot; it can be restored."""
    run_id = new_run(client)
    client.post(f"/v1/runs/{run_id}/dsl/generate", headers=FAKE)
    question = client.get(f"/v1/runs/{run_id}").json()["open_questions"][0]
    qid, target = question["question_id"], question["target_stage"]
    base = f"/v1/runs/{run_id}/questions/{qid}"

    def in_context() -> bool:
        return question["text"] in client.get(f"/v1/runs/{run_id}/context/{target}").text

    assert in_context()
    assert client.post(f"{base}/dismiss", json={"actor": " "}).json()["code"] == "ACTOR_REQUIRED"
    body = client.post(f"{base}/dismiss", json={"actor": "ann", "reason": "Out of scope."}).json()
    assert body["status"] == "dismissed" and body["dismissed_by"] == "ann" and body["dismissed_at"]
    assert body["dismissal_reason"] == "Out of scope."
    assert not in_context()
    answer = client.post(f"{base}/answer", json={"actor": "ann", "resolution": "x"})
    assert answer.status_code == 409 and answer.json()["code"] == "QUESTION_DISMISSED"
    again = client.post(f"{base}/dismiss", json={"actor": "ann"})
    assert again.status_code == 409 and again.json()["code"] == "QUESTION_NOT_OPEN"

    restored = client.post(f"{base}/restore").json()
    assert restored["status"] == "open" and restored["dismissed_by"] is None
    assert in_context()
    assert client.post(f"{base}/restore").json()["code"] == "QUESTION_NOT_DISMISSED"


def test_stage_failures_are_logged_without_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from mal_copilot.errors import LLMTransportError

    copilots = build_copilots(demo_settings(tmp_path))
    client = TestClient(create_app(lambda: copilots))

    def overloaded(*_: Any, **__: Any) -> Any:
        raise LLMTransportError("gemini: 503 overloaded (key sk-secret-123)")

    monkeypatch.setattr("mal_copilot.stages.stage1_dsl.service.Stage1Service.generate", overloaded)
    run_id = new_run(client)
    with caplog.at_level("WARNING"):
        response = client.post(
            f"/v1/runs/{run_id}/dsl/generate", headers={**FAKE, "X-LLM-Api-Key": "sk-secret-123"}
        )
    assert response.status_code == 502
    logged = [r.getMessage() for r in caplog.records if "LLM_TRANSPORT" in r.getMessage()]
    assert logged and "503 overloaded" in logged[0] and "sk-secret-123" not in logged[0]


def test_disabled_vertex_ai_is_reported_with_the_fix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from google.genai.errors import ClientError

    copilots = build_copilots(demo_settings(tmp_path))
    client = TestClient(create_app(lambda: copilots), raise_server_exceptions=False)
    payload = {
        "error": {
            "code": 403,
            "status": "PERMISSION_DENIED",
            "message": "Agent Platform API has not been used in project p before or it is disabled.",
            "details": [{"reason": "SERVICE_DISABLED", "metadata": {"service": "aiplatform.googleapis.com"}}],
        }
    }

    def disabled(*_: Any, **__: Any) -> Any:
        raise ClientError(403, payload)

    monkeypatch.setattr("mal_copilot.stages.stage1_dsl.service.Stage1Service.generate", disabled)
    run_id = new_run(client)
    response = client.post(f"/v1/runs/{run_id}/dsl/generate", headers=FAKE)
    body = response.json()
    assert response.status_code == 502 and body["code"] == "VERTEX_AI_DISABLED"
    assert "MALC_GEMINI_USE_VERTEX=false" in body["message"] and "SERVICE_DISABLED" in body["details"]


def test_gate_events_record_their_origin_and_the_eval_actor_is_reserved(client: TestClient) -> None:
    """D-062: the API refuses the evaluation engine's actor; events from the API are marked ``api``."""
    from mal_copilot.lco.origin import current_origin, gate_origin

    run_id = through_stage_2(client)
    response = client.post(
        f"/v1/runs/{run_id}/gates/dsl/reopen", json={"actor": " Eval-Auto ", "reason": "r"}
    )
    assert response.status_code == 422
    events = client.get(f"/v1/runs/{run_id}").json()["gate_events"]
    assert events and {e["origin"] for e in events} == {"api"}
    before = current_origin()
    with gate_origin("eval"):
        assert current_origin() == "eval"
    assert current_origin() == before  # restored after the block
