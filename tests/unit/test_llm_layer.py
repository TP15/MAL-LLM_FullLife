"""WP2 M6: provider-neutral LLM layer (offline)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from mal_copilot.errors import AnswerSourceMixed, FixtureMissing, LLMOutputError, LLMTransportError
from mal_copilot.lco.models import StageId
from mal_copilot.llm.base import CallContext, ProviderClient, RawResponse, parse_structured
from mal_copilot.llm.fake import FakeLLMClient
from mal_copilot.llm.ledger import LedgerLLMClient
from mal_copilot.llm.recording import RecordingLLMClient
from mal_copilot.llm.schema_utils import portable_schema
from mal_copilot.stages.stage1_dsl.mal_schema import MALModel


class Pair(BaseModel):
    name: str
    count: int


CTX = CallContext(run_id=None, stage=StageId.DSL, purpose="generation")


def test_fake_fixture_lookup_and_missing(tmp_path: Path) -> None:
    path = tmp_path / "dsl" / "generation" / "1.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"name": "a", "count": 2}')
    fake = FakeLLMClient(fixtures_dir=tmp_path)
    assert fake.generate_structured(system="s", prompt="p", schema=Pair, ctx=CTX).value == Pair(
        name="a", count=2
    )
    with pytest.raises(FixtureMissing):
        fake.generate_structured(
            system="s", prompt="p", schema=Pair, ctx=CallContext(None, StageId.DSL, "other")
        )
    assert len(fake.calls) == 2


def test_parse_structured_accepts_code_fence_and_rejects_invalid() -> None:
    assert parse_structured('```json\n{"name": "a", "count": 1}\n```', Pair).count == 1
    with pytest.raises(LLMOutputError):
        parse_structured('{"name": "a"}', Pair)
    with pytest.raises(LLMOutputError):
        parse_structured("not json", Pair)


def test_ledger_records_success_and_failure(repo, run_id) -> None:
    fake = FakeLLMClient(script=[{"name": "a", "count": 1}, {"name": "a"}])
    client = LedgerLLMClient(fake, repo)
    ctx = CallContext(run_id, StageId.DSL, "generation")
    client.generate_structured(system="s", prompt="prompt text", schema=Pair, ctx=ctx)
    with pytest.raises(LLMOutputError):
        client.generate_structured(
            system="s", prompt="p", schema=Pair, ctx=CallContext(run_id, StageId.DSL, "retry", 2)
        )
    ledger = repo.get_run(run_id).token_ledger
    assert [(e.purpose, e.attempt, e.succeeded) for e in ledger] == [
        ("generation", 1, True),
        ("retry", 2, False),
    ]
    assert ledger[0].input_tokens > 0 and ledger[0].provider == "fake"
    # Calls without run_id are not recorded.
    LedgerLLMClient(FakeLLMClient(script=[{"name": "b", "count": 2}]), repo).generate_structured(
        system="s", prompt="p", schema=Pair, ctx=CTX
    )
    assert len(repo.get_run(run_id).token_ledger) == 2


def test_a_run_never_mixes_recorded_and_live_answers(repo, run_id) -> None:
    """D-061: once a run has answers from one source (live, a replay set), no other source answers in it."""
    ctx = CallContext(run_id, StageId.DSL, "generation")
    replay = LedgerLLMClient(FakeLLMClient(script=[{"name": "a", "count": 1}] * 2), repo)
    replay.generate_structured(system="s", prompt="p", schema=Pair, ctx=ctx, model="replay:demo")
    replay.generate_structured(system="s", prompt="p", schema=Pair, ctx=ctx, model="replay:demo")
    with pytest.raises(AnswerSourceMixed):
        replay.generate_structured(system="s", prompt="p", schema=Pair, ctx=ctx, model="replay:e5-study")

    class Live(FakeLLMClient):
        pass

    live = LedgerLLMClient(Live(script=[{"name": "a", "count": 1}], provider="gemini"), repo)
    with pytest.raises(AnswerSourceMixed):
        live.generate_structured(system="s", prompt="p", schema=Pair, ctx=ctx, model="gemini-x")
    assert len(repo.get_run(run_id).token_ledger) == 2  # rejected calls are not recorded


def test_recording_client_writes_fake_layout(tmp_path: Path) -> None:
    recorder = RecordingLLMClient(FakeLLMClient(script=[{"name": "x", "count": 3}]), tmp_path)
    recorder.generate_structured(system="s", prompt="p", schema=Pair, ctx=CTX)
    replay = FakeLLMClient(fixtures_dir=tmp_path)
    assert replay.generate_structured(system="s", prompt="p", schema=Pair, ctx=CTX).value.count == 3


class FlakyProvider(ProviderClient):
    provider = "flaky"

    def __init__(self, failures: int) -> None:
        super().__init__("m", transport_attempts=3)
        self.failures = failures
        self.calls = 0

    def _call(self, **kwargs: Any) -> RawResponse:
        self.calls += 1
        if self.calls <= self.failures:
            raise TimeoutError("timeout")
        return RawResponse(text='{"name": "ok", "count": 1}', model="m", input_tokens=5, output_tokens=3)

    def _is_transient(self, exc: BaseException) -> bool:
        return isinstance(exc, TimeoutError)


def test_transport_retries_then_success(monkeypatch) -> None:
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda _: None)
    provider = FlakyProvider(failures=2)
    result = provider.generate_structured(system="s", prompt="p", schema=Pair, ctx=CTX)
    assert provider.calls == 3 and result.usage.input_tokens == 5


def test_transport_retries_exhausted(monkeypatch) -> None:
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda _: None)
    with pytest.raises(LLMTransportError):
        FlakyProvider(failures=5).generate_structured(system="s", prompt="p", schema=Pair, ctx=CTX)


class BudgetProvider(FlakyProvider):
    def __init__(self) -> None:
        super().__init__(failures=0)
        self.max_output_tokens = 100
        self.budgets: list[int] = []

    def _call(self, **kwargs: Any) -> RawResponse:
        self.budgets.append(kwargs["max_output_tokens"])
        return super()._call(**kwargs)


def test_call_context_overrides_the_output_token_budget() -> None:
    provider = BudgetProvider()
    provider.generate_structured(system="s", prompt="p", schema=Pair, ctx=CTX)
    big = CallContext(run_id=None, stage=StageId.DSL, purpose="generation", max_output_tokens=500)
    provider.generate_structured(system="s", prompt="p", schema=Pair, ctx=big)
    provider.generate_text(system="s", prompt="p", ctx=big)
    assert provider.budgets == [100, 500, 500]


def test_portable_schema_has_no_refs_and_closed_objects() -> None:
    schema = portable_schema(MALModel)
    text = str(schema)
    assert "$ref" not in text and "$defs" not in text and "'title'" not in text
    asset = schema["properties"]["categories"]["items"]["properties"]["assets"]["items"]
    assert asset["additionalProperties"] is False
    assert asset["properties"]["extends"]["type"] == ["string", "null"]
    step_type = asset["properties"]["attack_steps"]["items"]["properties"]["step_type"]
    assert step_type["enum"] == ["or", "and", "defense"]


def test_portable_schema_golden(tmp_path: Path) -> None:
    import json

    golden = Path(__file__).parent / "golden" / "malmodel_schema.json"
    current = json.dumps(portable_schema(MALModel), indent=1, sort_keys=True)
    if not golden.exists():  # first run creates the golden file
        golden.parent.mkdir(exist_ok=True)
        golden.write_text(current)
    assert current == golden.read_text()
