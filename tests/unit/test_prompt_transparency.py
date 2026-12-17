"""Prompt transparency (D-050): every model call is stored as sent and answered; a catalogue lists all
system prompts and templates."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from mal_copilot.api.app import create_app
from mal_copilot.config import Settings
from mal_copilot.pipeline import build_copilots, run_case
from mal_copilot.stages.stage1_dsl import prompts as s1
from mal_copilot.stages.stage3_sim.service import REPORT_SYSTEM_PROMPT
from tests.conftest import DEMO


def _settings(tmp_path: Path, **extra: object) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        storage_backend="local",
        local_data_dir=str(tmp_path / "data"),
        llm_provider="fake",
        fake_fixtures_dir=str(DEMO / "fixtures"),
        eval_synchronous=True,
        **extra,  # type: ignore[arg-type]
    )


def test_every_call_of_a_run_is_stored_and_viewable(tmp_path: Path) -> None:
    copilots = build_copilots(_settings(tmp_path))
    out = run_case(copilots, DEMO, tmp_path / "out")
    lco = copilots.repo.get_run(out.name)
    assert lco.token_ledger and all(e.call_blob_uri and e.call_sha256 for e in lco.token_ledger)

    client = TestClient(create_app(lambda: copilots))
    first = next(i for i, e in enumerate(lco.token_ledger) if e.purpose == "generation")
    call = client.get(f"/v1/runs/{out.name}/ledger/{first}/call").json()
    assert call["system"].startswith(s1.SYSTEM_PROMPT)
    assert lco.user_intent.text[:60] in call["prompt"]
    assert call["response"] and call["schema_name"] and call["response_schema"]
    assert call["purpose"] == "generation" and call["stage"] == "dsl"

    report = next(i for i, e in enumerate(lco.token_ledger) if e.purpose == "report")
    assert client.get(f"/v1/runs/{out.name}/ledger/{report}/call").json()["system"] == REPORT_SYSTEM_PROMPT
    missing = client.get(f"/v1/runs/{out.name}/ledger/9999/call")
    assert missing.status_code == 404


def test_recording_can_be_switched_off(tmp_path: Path) -> None:
    copilots = build_copilots(_settings(tmp_path, record_prompts=False))
    run_id = copilots.dsl.create_run("Phishing at an online shop.")
    copilots.dsl.generate("Phishing at an online shop.", run_id=run_id, actor="t")
    lco = copilots.repo.get_run(run_id)
    assert lco.token_ledger and not any(e.call_blob_uri for e in lco.token_ledger)
    client = TestClient(create_app(lambda: copilots))
    body = client.get(f"/v1/runs/{run_id}/ledger/0/call").json()
    assert body["code"] == "NO_CALL_RECORD"


def test_prompt_catalogue_lists_the_real_prompts(tmp_path: Path) -> None:
    copilots = build_copilots(_settings(tmp_path))
    client = TestClient(create_app(lambda: copilots))
    catalogue = client.get("/v1/prompts").json()
    entries = {p["id"]: p for g in catalogue["groups"] for p in g["prompts"]}
    assert entries["stage1.system"]["text"] == s1.SYSTEM_PROMPT
    assert entries["stage3.report"]["text"] == REPORT_SYSTEM_PROMPT
    for needed in ("stage2.system", "common.rationale", "common.digest", "eval.baseline", "eval.expert.3a"):
        assert entries[needed]["text"].strip(), needed
        assert "not available" not in entries[needed]["text"], needed
    assert "MAL_CODE" in entries["eval.requirements.prompt"]["placeholders"]
    assert catalogue["recording"] is True


def test_judge_calls_are_viewable(tmp_path: Path) -> None:
    copilots = build_copilots(_settings(tmp_path))
    client = TestClient(create_app(lambda: copilots))
    overrides = {"repetitions": 1, "judges": ["fake-a", "fake-b", "fake-c"]}
    assert (
        client.post(
            "/v1/eval/experiments",
            json={"template": "A-CAL", "experiment_id": "q2b-p", "overrides": overrides},
        ).status_code
        == 201
    )
    client.post("/v1/eval/experiments/q2b-p/start", json={})
    calls = client.get("/v1/eval/experiments/q2b-p/judge-calls").json()
    assert calls and {c["scorer"] for c in calls} >= {"requirements", "expert"}
    one = client.get(f"/v1/eval/experiments/q2b-p/judge-calls/{calls[0]['call_sha256']}").json()
    assert one["system"] and one["prompt"] and one["response"] and one["provider"]
    unknown = client.get("/v1/eval/experiments/q2b-p/judge-calls/" + "0" * 64).json()
    assert unknown["code"] == "UNKNOWN_CALL"
