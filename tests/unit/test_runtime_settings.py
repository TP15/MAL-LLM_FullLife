"""D-072: settings changed in the running tool (``/v1/settings``) instead of environment variables."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mal_copilot.api import eval_routes
from mal_copilot.api.app import create_app
from mal_copilot.config import Settings
from mal_copilot.pipeline import build_copilots
from mal_copilot.runtime_settings import (
    ENV_ONLY,
    FIELDS,
    KEY,
    RuntimeSettingsStore,
    SettingsRejected,
    apply,
    changes_llm,
    validate_value,
)
from mal_copilot.storage.kv import LocalKV, MemoryKV


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        storage_backend="local",
        local_data_dir=str(tmp_path / "data"),
        llm_provider="fake",
        eval_synchronous=True,
    )


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    copilots = build_copilots(_settings(tmp_path))
    return TestClient(create_app(lambda: copilots))


def _field(view: dict, key: str) -> dict:
    return next(f for f in view["fields"] if f["key"] == key)


def test_fields_are_settings_and_secrets_stay_out():
    keys = {f.key for f in FIELDS}
    assert not keys & set(ENV_ONLY)
    for key in keys:
        if key.startswith("caps."):
            continue
        assert key in Settings.model_fields, key
    for secret in ("gemini_api_key", "anthropic_api_key", "openai_api_key", "access_token", "github_token"):
        assert secret not in keys
    assert {"storage_backend", "malc_path", "client_llm_selection"} <= set(ENV_ONLY)


def test_validate_value_types_bounds_and_unknown_keys():
    assert validate_value("eval_expert_alignment", "per_pair") == "per_pair"
    assert validate_value("max_retries", "4") == 4
    assert validate_value("temperature", "") is None
    assert validate_value("model_main", "  ") is None
    assert validate_value("caps.summary", 300) == 300
    assert validate_value("eval_concurrency", {"gemini": 3}) == {"gemini": 3}
    with pytest.raises(SettingsRejected):
        validate_value("eval_expert_alignment", "sometimes")
    with pytest.raises(SettingsRejected):
        validate_value("inventory_quote_min_similarity", 1.5)
    with pytest.raises(SettingsRejected, match="environment variable"):
        validate_value("openai_api_key", "sk-x")
    with pytest.raises(SettingsRejected, match="not a setting"):
        validate_value("no_such_setting", 1)


def test_apply_overrides_and_ignore_stale_values(tmp_path: Path):
    base = _settings(tmp_path)
    effective = apply(base, {"max_retries": 7, "caps.summary": 321, "gone_setting": 1, "rag_top_k": "x"})
    assert effective.max_retries == 7 and effective.caps.summary == 321
    assert effective.rag_top_k == base.rag_top_k  # invalid stored value: ignored, never blocks the service
    assert base.max_retries != 7  # the start configuration is unchanged
    assert not changes_llm(base, effective)
    assert changes_llm(base, apply(base, {"llm_timeout_s": 12}))


def test_store_persists_merges_and_resets(tmp_path: Path):
    kv = LocalKV(tmp_path)
    store = RuntimeSettingsStore(kv)
    store.update({"max_retries": 5, "eval_expert_alignment": "per_pair"}, "A. Analyst")
    store.update({"max_retries": None, "temperature": ""}, None)
    other = RuntimeSettingsStore(LocalKV(tmp_path))  # another process on the same storage
    assert other.overrides() == {"eval_expert_alignment": "per_pair", "temperature": None}
    assert json.loads(kv.read(KEY) or "{}")["values"]["eval_expert_alignment"] == "per_pair"
    with pytest.raises(SettingsRejected):
        store.update({"max_retries": -1, "eval_expert_alignment": "per_pair"}, None)
    assert store.overrides()["eval_expert_alignment"] == "per_pair"  # nothing written on a rejection
    store.reset(None)
    assert RuntimeSettingsStore(MemoryKV()).overrides() == {} and store.overrides() == {}


def test_api_get_put_delete(client: TestClient):
    view = client.get("/v1/settings").json()
    alignment = _field(view, "eval_expert_alignment")
    assert alignment["kind"] == "choice" and set(alignment["choices"]) == {"per_pair", "combined"}
    assert alignment["value"] == alignment["start_value"] and not alignment["overridden"]
    assert any(e["env"] == "MALC_STORAGE_BACKEND" for e in view["environment_only"])

    r = client.put("/v1/settings", json={"values": {"eval_expert_alignment": "per_pair"}, "actor": "Tester"})
    assert r.status_code == 200, r.text
    changed = _field(r.json(), "eval_expert_alignment")
    assert changed["value"] == "per_pair" and changed["overridden"] and r.json()["updated_by"] == "Tester"

    bad = client.put("/v1/settings", json={"values": {"openai_api_key": "sk-secret", "max_retries": "x"}})
    assert bad.status_code == 422 and bad.json()["code"] == "SETTINGS_REJECTED"
    assert {d["key"] for d in bad.json()["details"]} == {"openai_api_key", "max_retries"}
    assert "sk-secret" not in bad.text

    reset = client.delete("/v1/settings").json()
    assert not _field(reset, "eval_expert_alignment")["overridden"]


def test_overrides_reach_the_routes_and_the_evaluation(client: TestClient):
    values = {"eval_expert_alignment": "per_pair", "model_cheap": "fake-x"}
    client.put("/v1/settings", json={"values": values})
    catalogue = client.get("/v1/llm/models").json()
    assert catalogue["default"]["light_model"] == "fake-x"
    client.get("/v1/eval/templates")  # builds the evaluation service with the current settings
    services = list(eval_routes._SERVICES.values())
    assert any(s.settings.eval_expert_alignment == "per_pair" for s in services)
    client.put("/v1/settings", json={"values": {"eval_expert_alignment": None}})
    client.get("/v1/eval/templates")
    assert all(s.settings.eval_expert_alignment == "combined" for s in eval_routes._SERVICES.values())
