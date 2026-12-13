"""Offline LLM client for tests and reproducible demos.

:class:`FakeLLMClient` never touches the network. Responses come either from

* a **fixture directory** - ``<fixtures_dir>/<stage or _run>/<purpose>/<attempt>.json`` for
  structured calls and ``.txt`` for text calls (the layout written by
  :class:`~mal_copilot.llm.recording.RecordingLLMClient`), or
* a **script** - a queue of responses (``str``, ``dict``, ``BaseModel``) or exceptions consumed in
  call order.

Every call is recorded in :attr:`FakeLLMClient.calls` so tests can assert on prompts.

**Rounds (D-055).** A fixture directory answers every repetition of a call with the same file, because
the attempt counter starts at 1 in each repair loop. A replay case can give a *later* invocation of the
same stage, purpose and attempt another answer: ``<attempt>.r<n>.json`` answers the n-th invocation
(n >= 2) in a run, and the highest round <= n that exists is used, falling back to ``<attempt>.json``.
The round comes from :attr:`FakeLLMClient.earlier_calls` (set by the factory from the run's token
ledger), so it survives a server restart and a run replays the same way from its export.

**Conditions (D-058).** A round file may have a condition next to it, ``<attempt>.r<n>.when.json``; the round
answers only if the condition holds for the prompt, otherwise the next lower round is tried. The condition
names two sections of the prompt by their markers (the *current* artifact and the analyst's *instruction*)
and holds when the current section exists and either already matches ``current.fixed`` (a correction is
never undone) or the instruction matches ``instruction.pattern``. A replay case uses this to correct a
fault only when the analyst's request names it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from mal_copilot.errors import FixtureMissing
from mal_copilot.llm.base import (
    CallContext,
    ImageInput,
    LLMUsage,
    StructuredResult,
    TextResult,
    parse_structured,
)

T = TypeVar("T", bound=BaseModel)


@dataclass
class RecordedCall:
    system: str
    prompt: str
    ctx: CallContext
    schema: str | None
    model: str | None
    images: int = 0  # number of images sent with the call


def _section(prompt: str, marker: dict[str, str]) -> str | None:
    """Text after the last ``marker["after"]`` up to the next ``marker["before"]`` (if given)."""
    start = prompt.rfind(marker["after"])
    if start < 0:
        return None
    start += len(marker["after"])
    end = prompt.find(marker["before"], start) if marker.get("before") else -1
    return prompt[start:end] if end >= 0 else prompt[start:]


def condition_holds(round_file: Path, prompt: str | None) -> bool:
    """Whether the condition of a round file (``*.when.json``, D-058) holds; no condition file: always."""
    when = round_file.with_name(f"{round_file.name.rsplit('.', 1)[0]}.when.json")
    if not when.exists():
        return True
    if prompt is None:
        return False
    spec = json.loads(when.read_text(encoding="utf-8"))
    current = _section(prompt, spec["current"])
    if current is None:
        return False
    if re.search(spec["current"]["fixed"], current, re.DOTALL):
        return True
    instruction = _section(prompt, spec["instruction"])
    return instruction is not None and re.search(spec["instruction"]["pattern"], instruction) is not None


def fixture_path(
    root: Path, ctx: CallContext, structured: bool, round_: int = 1, prompt: str | None = None
) -> Path:
    stage = ctx.stage.value if ctx.stage else "_run"
    ext = "json" if structured else "txt"
    for n in range(round_, 1, -1):
        later = root / stage / ctx.purpose / f"{ctx.attempt}.r{n}.{ext}"
        if later.exists() and condition_holds(later, prompt):
            return later
    return root / stage / ctx.purpose / f"{ctx.attempt}.{ext}"


@dataclass
class FakeLLMClient:
    fixtures_dir: str | Path | None = None
    script: list[Any] = field(default_factory=list)
    model_name: str = "fake-model"
    provider: str = "fake"
    calls: list[RecordedCall] = field(default_factory=list)
    #: Number of earlier successful calls with the same run, stage, purpose and attempt (rounds, D-055).
    earlier_calls: Callable[[CallContext], int] | None = None

    def _next(self, ctx: CallContext, structured: bool, prompt: str | None = None) -> str:
        if self.script:
            item = self.script.pop(0)
            if isinstance(item, BaseException):
                raise item
            if isinstance(item, BaseModel):
                return item.model_dump_json()
            return item if isinstance(item, str) else json.dumps(item)
        if self.fixtures_dir is not None:
            round_ = self.earlier_calls(ctx) + 1 if self.earlier_calls and ctx.run_id else 1
            path = fixture_path(Path(self.fixtures_dir), ctx, structured, round_, prompt)
            if path.exists():
                return path.read_text(encoding="utf-8")
            raise FixtureMissing(f"no fixture at {path}")
        raise FixtureMissing(f"no scripted response left for {ctx.purpose} (attempt {ctx.attempt})")

    def _usage(self, prompt: str, text: str, model: str | None) -> LLMUsage:
        # Deterministic pseudo token counts (4 characters per token) keep ledger tests meaningful.
        return LLMUsage(
            provider=self.provider,
            model=model or self.model_name,
            input_tokens=len(prompt) // 4,
            output_tokens=len(text) // 4,
            cached_tokens=0,
            latency_ms=0,
        )

    def generate_structured(
        self,
        *,
        system: str,
        prompt: str,
        schema: type[T],
        ctx: CallContext,
        model: str | None = None,
        temperature: float | None = None,
    ) -> StructuredResult[T]:
        self.calls.append(RecordedCall(system, prompt, ctx, schema.__name__, model))
        text = self._next(ctx, structured=True, prompt=prompt)
        try:
            value = parse_structured(text, schema)
        except Exception as exc:
            exc.usage = self._usage(system + prompt, text, model)  # type: ignore[attr-defined]
            raise
        return StructuredResult(value=value, raw_text=text, usage=self._usage(system + prompt, text, model))

    def generate_text(
        self,
        *,
        system: str,
        prompt: str,
        ctx: CallContext,
        model: str | None = None,
        temperature: float | None = None,
        images: Sequence[ImageInput] = (),
    ) -> TextResult:
        self.calls.append(RecordedCall(system, prompt, ctx, None, model, len(images)))
        text = self._next(ctx, structured=False, prompt=prompt)
        return TextResult(text=text, usage=self._usage(system + prompt, text, model))
