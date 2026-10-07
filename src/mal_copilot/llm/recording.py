"""Record real LLM responses as offline fixtures.

:class:`RecordingLLMClient` passes every call through to a real provider and writes the raw answer
into the fixture layout read by :class:`~mal_copilot.llm.fake.FakeLLMClient`. A run with a real
model can therefore be replayed offline - byte for byte - which makes the paper's case study
reproducible without API access.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mal_copilot.llm.base import CallContext, LLMClient, StructuredResult, TextResult
from mal_copilot.llm.fake import fixture_path


class RecordingLLMClient:
    def __init__(self, inner: LLMClient, out_dir: str | Path) -> None:
        self.inner = inner
        self.out_dir = Path(out_dir)
        self.provider = inner.provider

    def _write(self, ctx: CallContext, text: str, structured: bool) -> None:
        path = fixture_path(self.out_dir, ctx, structured)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def generate_structured(self, *, ctx: CallContext, **kwargs: Any) -> StructuredResult[Any]:
        try:
            result = self.inner.generate_structured(ctx=ctx, **kwargs)
        except Exception as exc:
            raw = getattr(exc, "raw_text", None)
            if raw:
                self._write(ctx, raw, structured=True)  # record invalid answers too
            raise
        self._write(ctx, result.raw_text, structured=True)
        return result

    def generate_text(self, *, ctx: CallContext, **kwargs: Any) -> TextResult:
        result = self.inner.generate_text(ctx=ctx, **kwargs)
        self._write(ctx, result.text, structured=False)
        return result
