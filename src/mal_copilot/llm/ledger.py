"""Token ledger decorator.

:class:`LedgerLLMClient` wraps any :class:`~mal_copilot.llm.base.LLMClient` and writes one
:class:`~mal_copilot.lco.models.TokenLedgerEntry` per call into the run's LCO - also for failed
calls (``succeeded=False``). The ledger is the instrumentation for the cost/efficiency evaluation:
it records provider, model actually used, token counts, latency, purpose and attempt number.
With a blob store it also stores every call as sent and answered (system prompt, prompt, schema, answer)
and links it from the entry (prompt transparency, D-050; ``MALC_RECORD_PROMPTS``).
"""

from __future__ import annotations

import logging
from typing import Any, TypeVar

from pydantic import BaseModel

from mal_copilot.errors import AnswerSourceMixed
from mal_copilot.lco.models import TokenLedgerEntry, utcnow
from mal_copilot.llm.base import CallContext, LLMClient, LLMUsage, StructuredResult, TextResult
from mal_copilot.llm.call_record import build_record, put_record
from mal_copilot.storage.base import BlobRef, BlobStore
from mal_copilot.storage.repository import LCORepository

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


def answer_source(provider: str, model: str | None) -> str:
    """Where the answers of a call come from: a named replay set, the server's fixtures, or a live model."""
    if provider != "fake":
        return "live"
    return model if model and model.startswith("replay:") else "fake"


class LedgerLLMClient:
    def __init__(self, inner: LLMClient, repo: LCORepository, blobs: BlobStore | None = None) -> None:
        self.inner = inner
        self.repo = repo
        self.blobs = blobs
        self.provider = inner.provider

    def _store_call(
        self,
        ctx: CallContext,
        kwargs: dict[str, Any],
        response: str | None,
        error: BaseException | None,
        usage: LLMUsage | None,
    ) -> BlobRef | None:
        if ctx.run_id is None or self.blobs is None:
            return None
        try:
            record = build_record(
                provider=usage.provider if usage else self.provider,
                ctx=ctx,
                kwargs=kwargs,
                response=response,
                error=error,
                model=usage.model if usage else None,
            )
            return put_record(self.blobs, ctx.run_id, record)
        except Exception:  # transparency must never break a run
            log.warning("could not store the call record", exc_info=True)
            return None

    def _record(
        self,
        ctx: CallContext,
        usage: LLMUsage | None,
        model: str | None,
        ok: bool,
        call: BlobRef | None = None,
    ) -> None:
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
                call_blob_uri=call.uri if call else None,
                call_sha256=call.sha256 if call else None,
            ),
        )

    def _check_source(self, ctx: CallContext, model: str | None) -> None:
        """A run never mixes recorded and live answers (D-061): the round counting of a replay (D-055)
        and the evaluation of a live run both assume one source per run."""
        if ctx.run_id is None:
            return
        wanted = answer_source(self.provider, model)
        for entry in self.repo.get_run(ctx.run_id).token_ledger:
            used = answer_source(entry.provider, entry.model)
            if used != wanted:
                raise AnswerSourceMixed(
                    f"run {ctx.run_id} already has answers from '{used}'; "
                    f"it cannot continue with '{wanted}'. "
                    "Switch the replay mode back, or start a new run (or a branch) for the other source."
                )
            return  # all entries were checked when they were written

    def generate_structured(self, *, ctx: CallContext, **kwargs: Any) -> StructuredResult[Any]:
        self._check_source(ctx, kwargs.get("model"))
        try:
            result = self.inner.generate_structured(ctx=ctx, **kwargs)
        except Exception as exc:
            usage = getattr(exc, "usage", None)
            call = self._store_call(ctx, kwargs, getattr(exc, "raw_text", None), exc, usage)
            self._record(ctx, usage, kwargs.get("model"), ok=False, call=call)
            raise
        call = self._store_call(ctx, kwargs, result.raw_text, None, result.usage)
        self._record(ctx, result.usage, kwargs.get("model"), ok=True, call=call)
        return result

    def generate_text(self, *, ctx: CallContext, **kwargs: Any) -> TextResult:
        self._check_source(ctx, kwargs.get("model"))
        try:
            result = self.inner.generate_text(ctx=ctx, **kwargs)
        except Exception as exc:
            usage = getattr(exc, "usage", None)
            call = self._store_call(ctx, kwargs, getattr(exc, "raw_text", None), exc, usage)
            self._record(ctx, usage, kwargs.get("model"), ok=False, call=call)
            raise
        call = self._store_call(ctx, kwargs, result.text, None, result.usage)
        self._record(ctx, result.usage, kwargs.get("model"), ok=True, call=call)
        return result
