"""LLM client decorators used by evaluation runs (FR-18, NFR-3).

* :class:`CapturingLLMClient` keeps every raw answer of a unit in memory, keyed by the fixture path
  of :class:`~mal_copilot.llm.fake.FakeLLMClient`; the engine stores the capture as one blob, so a
  unit can be replayed offline (Q10).
* :class:`EvalLedgerLLMClient` is the token ledger with the evaluation purpose prefix
  (``eval_generate:<purpose>``; the baseline already calls with ``eval_baseline``). Inside the call the
  stage purpose is unchanged, so fixtures and prompts are exactly those of a normal run.
"""

from __future__ import annotations

import contextlib
import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mal_copilot.llm.base import CallContext, LLMClient, LLMUsage, StructuredResult, TextResult
from mal_copilot.llm.fake import fixture_path
from mal_copilot.llm.ledger import LedgerLLMClient
from mal_copilot.storage.base import BlobRef, BlobStore
from mal_copilot.storage.repository import LCORepository

#: ``(level, message)`` - receives one line per model call (activity log of the progress view).
CallObserver = Callable[[str, str], None]


class CapturingLLMClient:
    def __init__(self, inner: LLMClient) -> None:
        self.inner = inner
        self.provider = inner.provider
        self.answers: dict[str, str] = {}
        self._lock = threading.Lock()

    def _keep(self, ctx: CallContext, text: str, structured: bool) -> None:
        key = str(fixture_path(Path(), ctx, structured))
        with self._lock:
            self.answers[key] = text

    def _keep_prompt(self, ctx: CallContext, kwargs: dict[str, Any]) -> None:
        """Prompts are kept next to the answers (``prompts/...``) for the context-membership scorer."""
        key = "prompts/" + str(fixture_path(Path(), ctx, False))
        with self._lock:
            self.answers[key] = f"{kwargs.get('system', '')}\n\n{kwargs.get('prompt', '')}"

    def generate_structured(self, *, ctx: CallContext, **kwargs: Any) -> StructuredResult[Any]:
        self._keep_prompt(ctx, kwargs)
        try:
            result = self.inner.generate_structured(ctx=ctx, **kwargs)
        except Exception as exc:
            raw = getattr(exc, "raw_text", None)
            if raw:
                self._keep(ctx, raw, structured=True)
            raise
        self._keep(ctx, result.raw_text, structured=True)
        return result

    def generate_text(self, *, ctx: CallContext, **kwargs: Any) -> TextResult:
        self._keep_prompt(ctx, kwargs)
        result = self.inner.generate_text(ctx=ctx, **kwargs)
        self._keep(ctx, result.text, structured=False)
        return result

    def dump(self) -> bytes:
        return json.dumps(self.answers, indent=1, sort_keys=True, ensure_ascii=False).encode()


def restore_fixtures(recording: bytes, target: Path) -> Path:
    """Write a capture back into the fixture layout (input of ``FakeLLMClient``)."""
    for key, text in json.loads(recording).items():
        path = target / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return target


class EvalLedgerLLMClient(LedgerLLMClient):
    """Ledger entries of evaluation generator calls carry the purpose ``eval_generate:<purpose>``.

    An optional ``observer`` gets one line before and one after every model call, so the progress view
    shows which call a unit is waiting for (D-048). Prompts and answers never go to the observer.
    """

    def __init__(
        self,
        inner: LLMClient,
        repo: LCORepository,
        observer: CallObserver | None = None,
        blobs: BlobStore | None = None,
    ) -> None:
        super().__init__(inner, repo, blobs)
        self.observer = observer

    def _notify(self, level: str, message: str) -> None:
        if self.observer is not None:
            with contextlib.suppress(Exception):  # the activity log must never break a run
                self.observer(level, message)

    @staticmethod
    def _label(ctx: CallContext) -> str:
        stage = getattr(ctx.stage, "value", ctx.stage)
        return f"{stage}/{ctx.purpose}, attempt {ctx.attempt}"

    def _record(
        self,
        ctx: CallContext,
        usage: LLMUsage | None,
        model: str | None,
        ok: bool,
        call: BlobRef | None = None,
    ) -> None:
        purpose = ctx.purpose if ctx.purpose.startswith("eval_") else f"eval_generate:{ctx.purpose}"
        super()._record(
            CallContext(ctx.run_id, ctx.stage, purpose, ctx.attempt, ctx.max_output_tokens),
            usage,
            model,
            ok,
            call,
        )
        if usage is not None:
            done = f"{usage.input_tokens + usage.output_tokens:,} tokens, {usage.latency_ms / 1000:.1f} s"
        else:
            done = "no usage reported"
        if ok:
            self._notify("info", f"model answered ({self._label(ctx)}): {done}")
        else:
            self._notify("warning", f"model call failed ({self._label(ctx)}): {done}")

    def generate_structured(self, *, ctx: CallContext, **kwargs: Any) -> StructuredResult[Any]:
        self._notify("info", f"calling {self.provider} {kwargs.get('model') or ''} ({self._label(ctx)})")
        return super().generate_structured(ctx=ctx, **kwargs)

    def generate_text(self, *, ctx: CallContext, **kwargs: Any) -> TextResult:
        self._notify("info", f"calling {self.provider} {kwargs.get('model') or ''} ({self._label(ctx)})")
        return super().generate_text(ctx=ctx, **kwargs)


def stage_purpose(purpose: str) -> str:
    """``eval_generate:generation`` -> ``generation`` (cost scorer)."""
    return purpose.split(":", 1)[1] if purpose.startswith("eval_generate:") else purpose
