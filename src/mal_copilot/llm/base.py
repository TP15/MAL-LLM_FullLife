"""Provider-neutral LLM interface (WP2 §12, D-016).

Every LLM call of the system goes through an :class:`LLMClient`. The interface has exactly two
operations:

* :meth:`LLMClient.generate_structured` - the answer must conform to a Pydantic model; the client
  passes the model's JSON schema to the provider's structured-output feature and validates the
  answer again with Pydantic (a provider guarantee is never trusted blindly).
* :meth:`LLMClient.generate_text` - free text, optionally about images (``images``): used only to
  turn an uploaded image into text that the supervisor reviews (D-037); every other call is text.

Concrete providers (Gemini, Claude, OpenAI) only implement one method, :meth:`ProviderClient._call`,
that sends ``system``/``prompt`` (and optionally a JSON schema) and returns the raw text plus the
token usage. Shared behaviour - timing, transport retries with exponential backoff and jitter,
JSON parsing, Pydantic validation - lives in :class:`ProviderClient`. Decorators add cross-cutting
concerns without touching the providers: :class:`~mal_copilot.llm.ledger.LedgerLLMClient` writes the
token ledger, :class:`~mal_copilot.llm.recording.RecordingLLMClient` records offline fixtures.

The interface is synchronous (D-012).
"""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Generic, Protocol, TypeVar

from pydantic import BaseModel, ValidationError
from tenacity import (
    Retrying,
    retry_if_exception,
    stop_after_attempt,
    wait_random_exponential,
)

from mal_copilot.errors import LLMOutputError, LLMOutputTruncated, LLMTransportError
from mal_copilot.lco.models import StageId
from mal_copilot.llm.schema_utils import portable_schema

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class CallContext:
    """Why a call is made - used for the token ledger and for fixture lookup."""

    run_id: str | None
    stage: StageId | None
    purpose: str  # generation, retry, rationale, glossary, digest, inventory, report, ...
    attempt: int = 1
    #: Output-token budget of this call; ``None`` uses the provider default (``MALC_LLM_MAX_OUTPUT_TOKENS``).
    max_output_tokens: int | None = None
    #: Named inputs the prompt was built from, e.g. ``("current", <artifact>)``, ``("instruction", <text>)``
    #: of a refinement. Never sent as such; the replay conditions (D-058, D-060) read them instead of
    #: cutting the prompt text apart.
    sections: tuple[tuple[str, str], ...] = ()

    def section(self, name: str) -> str | None:
        return next((text for key, text in self.sections if key == name), None)


@dataclass(frozen=True)
class ImageInput:
    """An image sent with a text call (PNG, JPEG, GIF or WEBP; D-037)."""

    data: bytes
    media_type: str

    def __repr__(self) -> str:  # never dump image bytes into logs or tracebacks
        return f"ImageInput({self.media_type}, {len(self.data)} bytes)"


@dataclass(frozen=True)
class LLMUsage:
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    latency_ms: int


@dataclass(frozen=True)
class StructuredResult(Generic[T]):
    value: T
    raw_text: str
    usage: LLMUsage


@dataclass(frozen=True)
class TextResult:
    text: str
    usage: LLMUsage


@dataclass(frozen=True)
class RawResponse:
    """What a provider returns: the raw text and token counts (latency is measured by the base)."""

    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    truncated: bool = False  # the answer stopped at the output-token budget


class LLMClient(Protocol):
    provider: str

    def generate_structured(
        self,
        *,
        system: str,
        prompt: str,
        schema: type[T],
        ctx: CallContext,
        model: str | None = None,
        temperature: float | None = None,
    ) -> StructuredResult[T]: ...

    def generate_text(
        self,
        *,
        system: str,
        prompt: str,
        ctx: CallContext,
        model: str | None = None,
        temperature: float | None = None,
        images: Sequence[ImageInput] = (),
    ) -> TextResult: ...


def parse_structured(raw_text: str, schema: type[T]) -> T:
    """Parse and validate a JSON answer; raise :class:`LLMOutputError` on failure.

    Tolerates a Markdown code fence around the JSON, which some models emit despite JSON mode.
    """
    text = raw_text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        text = text.rsplit("```", 1)[0]
    try:
        return schema.model_validate(json.loads(text))
    except json.JSONDecodeError as exc:
        raise LLMOutputError(raw_text, f"invalid JSON: {exc}") from exc
    except ValidationError as exc:
        raise LLMOutputError(raw_text, json.loads(exc.json())) from exc


class ProviderClient(ABC):
    """Shared implementation for real providers. Subclasses implement :meth:`_call`."""

    provider: str = "abstract"

    def __init__(
        self,
        default_model: str,
        timeout_s: int = 300,
        transport_attempts: int = 5,
        max_output_tokens: int = 32000,
        default_temperature: float | None = None,
    ) -> None:
        self.default_model = default_model
        self.timeout_s = timeout_s
        self.transport_attempts = transport_attempts
        self.max_output_tokens = max_output_tokens
        self.default_temperature = default_temperature

    # ---- to be implemented by providers -----------------------------------------------------

    @abstractmethod
    def _call(
        self,
        *,
        system: str,
        prompt: str,
        json_schema: dict[str, Any] | None,
        schema_name: str,
        model: str,
        temperature: float | None,
        max_output_tokens: int,
        images: Sequence[ImageInput] = (),
    ) -> RawResponse:
        """Send one request. ``json_schema`` is ``None`` for free-text calls; ``images`` precede
        the prompt in the user message."""

    @abstractmethod
    def _is_transient(self, exc: BaseException) -> bool:
        """True for errors worth retrying (HTTP 429, 5xx, timeouts, connection errors)."""

    # ---- shared logic ------------------------------------------------------------------------

    def _invoke(
        self,
        system: str,
        prompt: str,
        json_schema: dict[str, Any] | None,
        schema_name: str,
        model: str | None,
        temperature: float | None,
        images: Sequence[ImageInput] = (),
        max_output_tokens: int | None = None,
    ) -> tuple[RawResponse, int]:
        chosen = model or self.default_model
        temp = temperature if temperature is not None else self.default_temperature
        retrying = Retrying(
            stop=stop_after_attempt(self.transport_attempts),
            wait=wait_random_exponential(multiplier=1, max=30),
            retry=retry_if_exception(self._is_transient),
            reraise=True,
        )
        start = time.perf_counter()
        try:
            for attempt in retrying:
                with attempt:
                    raw = self._call(
                        system=system,
                        prompt=prompt,
                        json_schema=json_schema,
                        schema_name=schema_name,
                        model=chosen,
                        temperature=temp,
                        max_output_tokens=max_output_tokens or self.max_output_tokens,
                        images=images,
                    )
        except Exception as exc:
            if self._is_transient(exc):
                raise LLMTransportError(f"{self.provider}: {exc}") from exc
            raise
        return raw, int((time.perf_counter() - start) * 1000)

    def _usage(self, raw: RawResponse, latency_ms: int) -> LLMUsage:
        return LLMUsage(
            provider=self.provider,
            model=raw.model,
            input_tokens=raw.input_tokens,
            output_tokens=raw.output_tokens,
            cached_tokens=raw.cached_tokens,
            latency_ms=latency_ms,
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
        raw, latency = self._invoke(
            system,
            prompt,
            portable_schema(schema),
            schema.__name__,
            model,
            temperature,
            max_output_tokens=ctx.max_output_tokens,
        )
        if raw.truncated:
            budget = ctx.max_output_tokens or self.max_output_tokens
            exc = LLMOutputTruncated(
                raw.text[-2000:],
                f"answer truncated at the output-token budget ({budget} tokens); raise "
                "MALC_LLM_MAX_OUTPUT_TOKENS_LANGUAGE (stage 1) or MALC_LLM_MAX_OUTPUT_TOKENS",
            )
            exc.usage = self._usage(raw, latency)
            raise exc
        try:
            value = parse_structured(raw.text, schema)
        except LLMOutputError as exc:
            exc.usage = self._usage(raw, latency)
            raise
        return StructuredResult(value=value, raw_text=raw.text, usage=self._usage(raw, latency))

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
        raw, latency = self._invoke(
            system, prompt, None, "text", model, temperature, images, max_output_tokens=ctx.max_output_tokens
        )
        return TextResult(text=raw.text, usage=self._usage(raw, latency))
