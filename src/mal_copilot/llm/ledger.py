"""Token ledger decorator.

:class:`LedgerLLMClient` wraps any :class:`~mal_copilot.llm.base.LLMClient` and writes one
:class:`~mal_copilot.lco.models.TokenLedgerEntry` per call into the run's LCO - also for failed
calls (``succeeded=False``). The ledger is the instrumentation for the cost/efficiency evaluation:
it records provider, model actually used, token counts, latency, purpose and attempt number.
"""

from __future__ import annotations

from typing import Any, TypeVar

from pydantic import BaseModel

from mal_copilot.lco.models import TokenLedgerEntry, utcnow
from mal_copilot.llm.base import CallContext, LLMClient, LLMUsage, StructuredResult, TextResult
from mal_copilot.storage.repository import LCORepository

T = TypeVar("T", bound=BaseModel)


class LedgerLLMClient:
    def __init__(self, inner: LLMClient, repo: LCORepository) -> None:
        self.inner = inner
        self.repo = repo
        self.provider = inner.provider

    def _record(self, ctx: CallContext, usage: LLMUsage | None, model: str | None, ok: bool) -> None:
        if ctx.run_id is None:
            return
        self.repo.add_ledger_entry(
            ctx.run_id,
            TokenLedgerEntry(
                stage=ctx.stage,
                purpose=ctx.purpose,
                provider=usage.provider if usage else self.provider,
                model=usage.model if usage else (model or "unknown"),
                input_tokens=usage.input_tokens if usage else 0,
                output_tokens=usage.output_tokens if usage else 0,
                cached_tokens=usage.cached_tokens if usage else 0,
                latency_ms=usage.latency_ms if usage else 0,
                attempt=ctx.attempt,
                succeeded=ok,
                timestamp=utcnow(),
            ),
        )

    def generate_structured(self, *, ctx: CallContext, **kwargs: Any) -> StructuredResult[Any]:
        try:
            result = self.inner.generate_structured(ctx=ctx, **kwargs)
        except Exception as exc:
            self._record(ctx, getattr(exc, "usage", None), kwargs.get("model"), ok=False)
            raise
        self._record(ctx, result.usage, kwargs.get("model"), ok=True)
        return result

    def generate_text(self, *, ctx: CallContext, **kwargs: Any) -> TextResult:
        try:
            result = self.inner.generate_text(ctx=ctx, **kwargs)
        except Exception as exc:
            self._record(ctx, getattr(exc, "usage", None), kwargs.get("model"), ok=False)
            raise
        self._record(ctx, result.usage, kwargs.get("model"), ok=True)
        return result
