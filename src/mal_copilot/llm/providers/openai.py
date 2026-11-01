"""OpenAI models via the official ``openai`` SDK (Responses API).

Authentication: an API key (``MALC_OPENAI_API_KEY``, from Secret Manager on Google Cloud).
Structured output uses ``text.format = {type: json_schema, strict: false}``: the strict mode would
require every property to be mandatory, which the shared portable schema does not guarantee. The
answer is validated with Pydantic afterwards in any case.
"""

from __future__ import annotations

import base64
from collections.abc import Sequence
from typing import Any

from mal_copilot.llm.base import ImageInput, ProviderClient, RawResponse


class OpenAIClient(ProviderClient):
    provider = "openai"

    def __init__(self, default_model: str, *, api_key: str | None = None, **kwargs: Any) -> None:
        super().__init__(default_model, **kwargs)
        import openai

        self._client = openai.OpenAI(api_key=api_key, timeout=self.timeout_s, max_retries=0)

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
        request: dict[str, Any] = {
            "model": model,
            "instructions": system,
            "input": _input(prompt, images),
            "max_output_tokens": max_output_tokens,
        }
        if temperature is not None:
            request["temperature"] = temperature
        if json_schema is not None:
            request["text"] = {
                "format": {
                    "type": "json_schema",
                    "name": schema_name[:64],
                    "schema": json_schema,
                    "strict": False,
                }
            }
        response = self._client.responses.create(**request)
        usage = response.usage
        cached = 0
        if usage is not None and usage.input_tokens_details is not None:
            cached = usage.input_tokens_details.cached_tokens or 0
        return RawResponse(
            text=response.output_text or "",
            model=response.model or model,
            input_tokens=usage.input_tokens if usage else 0,
            output_tokens=usage.output_tokens if usage else 0,
            cached_tokens=cached,
            truncated=response.status == "incomplete"
            and response.incomplete_details is not None
            and response.incomplete_details.reason == "max_output_tokens",
        )

    def _is_transient(self, exc: BaseException) -> bool:
        import openai

        if isinstance(exc, (openai.RateLimitError, openai.APIConnectionError)):
            return True
        return isinstance(exc, openai.APIStatusError) and (exc.status_code == 429 or exc.status_code >= 500)


def _input(prompt: str, images: Sequence[ImageInput]) -> Any:
    """Plain text, or one user message with the images (as data URLs) and the text."""
    if not images:
        return prompt
    content: list[dict[str, Any]] = [
        {
            "type": "input_image",
            "detail": "high",
            "image_url": f"data:{i.media_type};base64,{base64.b64encode(i.data).decode('ascii')}",
        }
        for i in images
    ]
    content.append({"type": "input_text", "text": prompt})
    return [{"role": "user", "content": content}]
