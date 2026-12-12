"""Anthropic Claude via the official ``anthropic`` SDK.

Authentication: an API key (``MALC_ANTHROPIC_API_KEY``, from Secret Manager on Google Cloud) or,
with ``MALC_ANTHROPIC_USE_VERTEX=true``, Claude on Vertex AI using the service account.

Request settings
----------------
* Structured output uses ``output_config.format`` with a JSON schema.
* Current Claude models think adaptively; reasoning depth is controlled with
  ``output_config.effort`` (``MALC_ANTHROPIC_EFFORT``). They do not accept sampling parameters, so a
  configured temperature is ignored for this provider (documented in ``docs/llm_providers.md``).
* If the API rejects a response schema as too complex for constrained decoding ("compiled grammar is
  too large", HTTP 400), the call is repeated once without ``output_config.format``; the schema is then
  appended to the system prompt (``SCHEMA_IN_PROMPT_INSTRUCTION``). The answer is validated against the
  schema by the caller in either case (D-052).
* Responses are streamed (long structured outputs would otherwise risk HTTP timeouts).
* With ``MALC_ANTHROPIC_REFUSAL_FALLBACK=true`` (default, first-party API only) the server-side
  refusal fallback is enabled: if a safety classifier declines a request - which can happen for
  security content such as attack descriptions - the API re-runs it on a fallback model. The model
  that actually answered is recorded in the token ledger, so experiments remain auditable.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Sequence
from typing import Any

from mal_copilot.errors import LLMOutputError
from mal_copilot.llm.base import ImageInput, ProviderClient, RawResponse

_FALLBACK_BETA = "server-side-fallback-2026-07-01"

#: Appended to the system prompt when a schema is too large for constrained decoding (D-052).
SCHEMA_IN_PROMPT_INSTRUCTION = (
    "\n\nAnswer with one JSON object only (no prose, no Markdown fence) that conforms to this JSON "
    "schema:\n{schema}"
)


def _grammar_too_large(exc: BaseException) -> bool:
    """True for the 400 the API returns when a response schema is too complex to compile."""
    import anthropic

    return isinstance(exc, anthropic.BadRequestError) and "grammar is too large" in str(exc)


class AnthropicClient(ProviderClient):
    provider = "anthropic"

    def __init__(
        self,
        default_model: str,
        *,
        api_key: str | None = None,
        use_vertex: bool = False,
        project: str | None = None,
        location: str = "global",
        effort: str = "high",
        refusal_fallback: bool = True,
        **kwargs: Any,
    ) -> None:
        super().__init__(default_model, **kwargs)
        import anthropic

        if use_vertex:
            vertex_args: dict[str, Any] = {"project_id": project} if project else {}
            self._client: Any = anthropic.AnthropicVertex(
                region=location, timeout=self.timeout_s, max_retries=0, **vertex_args
            )
        else:
            self._client = anthropic.Anthropic(api_key=api_key, timeout=self.timeout_s, max_retries=0)
        self.effort = effort
        self.refusal_fallback = refusal_fallback and not use_vertex
        #: Schemas the API rejected as too large; later calls skip the rejected first attempt.
        self._unconstrained: set[str] = set()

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
        if schema_name not in self._unconstrained:
            try:
                return self._send(
                    system, prompt, json_schema, model, max_output_tokens, images, constrained=True
                )
            except Exception as exc:
                if json_schema is None or not _grammar_too_large(exc):
                    raise
                self._unconstrained.add(schema_name)
        return self._send(system, prompt, json_schema, model, max_output_tokens, images, constrained=False)

    def _send(
        self,
        system: str,
        prompt: str,
        json_schema: dict[str, Any] | None,
        model: str,
        max_output_tokens: int,
        images: Sequence[ImageInput],
        *,
        constrained: bool,
    ) -> RawResponse:
        output_config: dict[str, Any] = {"effort": self.effort}
        if json_schema is not None and constrained:
            output_config["format"] = {"type": "json_schema", "schema": json_schema}
        elif json_schema is not None:
            system = system + SCHEMA_IN_PROMPT_INSTRUCTION.format(schema=json.dumps(json_schema))
        request: dict[str, Any] = {
            "model": model,
            "max_tokens": max_output_tokens,
            "system": system,
            "messages": [{"role": "user", "content": _content(prompt, images)}],
            "thinking": {"type": "adaptive"},
            "output_config": output_config,
        }
        if self.refusal_fallback:
            stream = self._client.beta.messages.stream(**request, betas=[_FALLBACK_BETA], fallbacks="default")
        else:
            stream = self._client.messages.stream(**request)
        with stream as s:
            message = s.get_final_message()

        if message.stop_reason == "refusal":
            raise LLMOutputError("", f"model declined the request ({message.stop_details})")
        text = "".join(block.text for block in message.content if block.type == "text")
        usage = message.usage
        return RawResponse(
            text=text,
            model=message.model,
            input_tokens=(usage.input_tokens or 0) + (usage.cache_creation_input_tokens or 0),
            output_tokens=usage.output_tokens or 0,
            cached_tokens=usage.cache_read_input_tokens or 0,
            truncated=message.stop_reason == "max_tokens",
        )

    def _is_transient(self, exc: BaseException) -> bool:
        import anthropic

        if isinstance(exc, (anthropic.RateLimitError, anthropic.APIConnectionError)):
            return True
        return isinstance(exc, anthropic.APIStatusError) and (
            exc.status_code == 429 or exc.status_code >= 500
        )


def _content(prompt: str, images: Sequence[ImageInput]) -> Any:
    """Plain text, or image blocks followed by the text block."""
    if not images:
        return prompt
    blocks: list[dict[str, Any]] = [
        {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": i.media_type,
                "data": base64.b64encode(i.data).decode("ascii"),
            },
        }
        for i in images
    ]
    return [*blocks, {"type": "text", "text": prompt}]
