"""Shared test fixtures.

The unit suite is fully offline: storage is in memory / in ``tmp_path``, every LLM call goes to a
:class:`~mal_copilot.llm.fake.FakeLLMClient`. Tests marked ``integration`` need network access,
cloud credentials or external binaries and are skipped otherwise.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mal_copilot.config import Settings
from mal_copilot.lco import adapters
from mal_copilot.lco.models import ArtifactKind, LifecycleContext, StageId, UserIntent, utcnow
from mal_copilot.llm.fake import FakeLLMClient
from mal_copilot.storage.local import LocalBlobStore, MemoryDocumentStore
from mal_copilot.storage.repository import LCORepository

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "cases" / "demo"


class DummyAdapter:
    """Stage adapter for WP2 tests: the artifact is a JSON list of element names."""

    def __init__(self, stage: StageId) -> None:
        self.stage = stage
        self.primary_kind = adapters.PRIMARY_KIND[stage]

    def elements(self, artifact_bytes: bytes) -> set[str]:
        return set(json.loads(artifact_bytes))

    def digest_material(self, lco: LifecycleContext, artifact_bytes: bytes) -> str:
        return "elements: " + ", ".join(sorted(self.elements(artifact_bytes)))

    def render_tier0(self, artifact_bytes: bytes) -> str:
        return "ELEMENTS " + " ".join(sorted(self.elements(artifact_bytes)))


@pytest.fixture
def dummy_adapters():
    saved = dict(adapters._REGISTRY)
    for stage in StageId:
        adapters.register_adapter(DummyAdapter(stage))
    yield
    adapters._REGISTRY.clear()
    adapters._REGISTRY.update(saved)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        storage_backend="memory",
        local_data_dir=str(tmp_path),
        llm_provider="fake",
        max_retries=3,
    )


@pytest.fixture
def repo() -> LCORepository:
    return LCORepository(MemoryDocumentStore())


@pytest.fixture
def blobs(tmp_path: Path) -> LocalBlobStore:
    return LocalBlobStore(tmp_path / "blobs")


@pytest.fixture
def run_id(repo: LCORepository) -> str:
    return repo.create_run(UserIntent(text="Model a small web shop.", created_at=utcnow()))


@pytest.fixture
def fake() -> FakeLLMClient:
    return FakeLLMClient()


PRIMARY = {s: adapters.PRIMARY_KIND[s] for s in StageId}
__all__ = ["ArtifactKind", "DEMO", "DummyAdapter", "PRIMARY", "ROOT"]
