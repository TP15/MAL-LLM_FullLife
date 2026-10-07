"""Integration tests against real services. Each test is skipped unless its credentials are set.

Run with ``uv run pytest -m integration``. Required environment variables:

* Gemini:     ``MALC_VERTEX_PROJECT`` (Vertex AI via ADC) or ``MALC_GEMINI_API_KEY``
* Claude:     ``MALC_ANTHROPIC_API_KEY``
* OpenAI:     ``MALC_OPENAI_API_KEY``
* malc:       ``MALC_MALC_PATH`` (reference compiler binary)
* GCS:        ``MALC_GCS_BUCKET`` (+ Application Default Credentials)
* live case:  ``MALC_LIVE_PROVIDER`` = gemini | anthropic | openai
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from pydantic import BaseModel

from mal_copilot.config import Settings
from mal_copilot.lco.models import StageId, UserIntent, utcnow
from mal_copilot.llm.base import CallContext
from mal_copilot.llm.factory import build_llm
from mal_copilot.validators.malc import MalcValidator
from tests.conftest import DEMO, ROOT

pytestmark = pytest.mark.integration


class Capital(BaseModel):
    country: str
    capital: str


def _settings(**values: object) -> Settings:
    return Settings(storage_backend="memory", **values)  # type: ignore[arg-type]


PROVIDERS = {
    "gemini": lambda: bool(os.getenv("MALC_VERTEX_PROJECT") or os.getenv("MALC_GEMINI_API_KEY")),
    "anthropic": lambda: bool(os.getenv("MALC_ANTHROPIC_API_KEY")),
    "openai": lambda: bool(os.getenv("MALC_OPENAI_API_KEY")),
}


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
def test_structured_call_and_ledger(provider: str) -> None:
    if not PROVIDERS[provider]():
        pytest.skip(f"no credentials for {provider}")
    settings = _settings(llm_provider=provider, gemini_use_vertex=bool(os.getenv("MALC_VERTEX_PROJECT")))
    from mal_copilot.storage.factory import build_storage

    repo, _ = build_storage(settings)
    run_id = repo.create_run(UserIntent(text="integration test", created_at=utcnow()))
    llm = build_llm(settings, repo)
    result = llm.generate_structured(
        system="Answer with the requested JSON.",
        prompt="What is the capital of Sweden?",
        schema=Capital,
        ctx=CallContext(run_id, StageId.DSL, "integration"),
    )
    assert result.value.capital.lower() == "stockholm"
    entry = repo.get_run(run_id).token_ledger[0]
    assert entry.succeeded and entry.provider == provider
    assert entry.input_tokens > 0 and entry.output_tokens > 0


def test_reference_malc_binary(tmp_path: Path) -> None:
    path = os.getenv("MALC_MALC_PATH")
    bundled = ROOT / "MAL-LLM Backend" / "deployment_folder" / "malc"
    if not path and bundled.exists():  # binary of the original MAL-LLM backend
        import shutil
        import stat

        path = str(tmp_path / "malc")
        shutil.copy(bundled, path)
        Path(path).chmod(Path(path).stat().st_mode | stat.S_IEXEC)
    if not path:
        pytest.skip("no malc binary")
    validator = MalcValidator(malc_path=path)
    assert validator.validate((DEMO / "expected/language.mal").read_text()).passed
    broken = (DEMO / "expected/language.mal").read_text().replace("-> machines.connect", "-> hosts.connect")
    assert not validator.validate(broken).passed


def test_gcs_storage_round_trip() -> None:
    bucket = os.getenv("MALC_GCS_BUCKET")
    if not bucket:
        pytest.skip("MALC_GCS_BUCKET not set")
    from mal_copilot.storage.gcs import GCSBlobStore, GCSDocumentStore

    prefix = f"integration-tests/{uuid.uuid4()}"
    blobs, docs = GCSBlobStore(bucket, prefix), GCSDocumentStore(bucket, prefix)
    ref = blobs.put("run", StageId.DSL, b"hello", "text/plain", "txt")
    assert blobs.put("run", StageId.DSL, b"hello", "text/plain", "txt") == ref  # idempotent
    assert blobs.get(ref.uri, ref.sha256) == b"hello"
    docs.write("run", "{}", None)
    text, token = docs.read("run")  # type: ignore[misc]
    docs.write("run", '{"a": 1}', token)
    assert docs.list_ids() == ["run"]


def test_live_case_study(tmp_path: Path) -> None:
    provider = os.getenv("MALC_LIVE_PROVIDER")
    if not provider:
        pytest.skip("MALC_LIVE_PROVIDER not set")
    from mal_copilot.pipeline import build_copilots, run_case

    settings = _settings(
        llm_provider=provider, local_data_dir=str(tmp_path), record_fixtures_dir=str(tmp_path / "recorded")
    )
    out = run_case(build_copilots(settings), DEMO, tmp_path / "out")
    assert (out / "report.md").exists()
