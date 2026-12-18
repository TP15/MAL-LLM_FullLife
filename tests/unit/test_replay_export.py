"""Offline replay of an exported experiment (D-082): the replay reproduces every artifact and score record,
and a changed prompt is detected."""

from __future__ import annotations

import importlib.util
import zipfile
from pathlib import Path

import pytest

from mal_copilot.config import Settings
from mal_copilot.evaluation.experiments import ExperimentEngine
from mal_copilot.evaluation.export import export_experiment
from mal_copilot.evaluation.store import EvalStore, MemoryKV
from mal_copilot.storage.local import LocalBlobStore, MemoryDocumentStore
from mal_copilot.storage.repository import LCORepository

REPO = Path(__file__).resolve().parents[2]
JUDGES = ["fake-a", "fake-b", "fake-c"]


def _tool():
    path = REPO / "eval/tools/replay_export.py"
    spec = importlib.util.spec_from_file_location("replay_export", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def exported(tmp_path_factory) -> Path:
    tmp = tmp_path_factory.mktemp("replay")
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        storage_backend="memory",
        local_data_dir=str(tmp),
        llm_provider="fake",
        max_retries=3,
    )
    engine = ExperimentEngine(
        settings, LCORepository(MemoryDocumentStore()), LocalBlobStore(tmp / "b"), EvalStore(MemoryKV())
    )
    engine.create("A-ROLE", {"factors": {"provider": ["fake"]}, "repetitions": 2, "judges": JUDGES}, "A-ROLE")
    engine.run("A-ROLE")
    zipfile.ZipFile(__import__("io").BytesIO(export_experiment(engine, "A-ROLE"))).extractall(tmp / "x")
    return tmp / "x" / "A-ROLE"


def test_replay_reproduces_artifacts_and_scores(exported):
    result = _tool().replay(exported, None)
    assert result["generation_units"] == 2 and result["generation_identical"] == 2
    assert result["score_records_stored"] > 0
    assert result["score_records_identical"] == result["score_records_stored"]
    assert not result["score_records_differing"] and not result["score_records_missing"]
    assert result["judge_calls_replayed"] > 0 and result["judge_answers_unused"] == 0
    assert result["skipped_scorers"] == ["cost"]


def test_replay_detects_a_changed_judge_prompt(exported, monkeypatch):
    from mal_copilot.evaluation.judges import JudgeCaller

    original = JudgeCaller._call_record

    def changed(self, purpose, call, system, prompt, schema, raw):
        return original(self, purpose, call, system, prompt + " ", schema, raw)

    monkeypatch.setattr(JudgeCaller, "_call_record", changed)
    result = _tool().replay(exported, None)
    assert result["generation_identical"] == 2
    assert result["score_records_differing"]
