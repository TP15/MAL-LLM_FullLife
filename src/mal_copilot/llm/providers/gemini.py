"""Google Gemini via the ``google-genai`` SDK.

Two authentication modes (D-005, D-016):

* **Vertex AI** (default, recommended on Google Cloud): Application Default Credentials - the
  attached service account on Cloud Run, ``gcloud auth application-default login`` locally.
* **Gemini Developer API**: an API key (``MALC_GEMINI_API_KEY``), e.g. for quick local tests.

Structured output uses ``response_mime_type="application/json"`` with ``response_json_schema``.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from mal_copilot.llm.base import ImageInput, ProviderClient, RawResponse


class GeminiClient(ProviderClient):
    provider = "gemini"

    def __init__(
        self,
        default_model: str,
        *,
        use_vertex: bool = True,
        project: str | None = None,
        location: str = "global",
        api_key: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(default_model, **kwargs)
        from google import genai
        from google.genai import types

        http = types.HttpOptions(timeout=self.timeout_s * 1000)
        if use_vertex:
            self._client = genai.Client(vertexai=True, project=project, location=location, http_options=http)
        else:
            self._client = genai.Client(api_key=api_key, http_options=http)
        self._types = types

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
        config: dict[str, Any] = {
            "system_instruction": system,
            "max_output_tokens": max_output_tokens,
        }
        if temperature is not None:
            config["temperature"] = temperature
        if json_schema is not None:
            config["response_mime_type"] = "application/json"
            config["response_json_schema"] = json_schema
        contents: Any = prompt
        if images:
            parts = [self._types.Part.from_bytes(data=i.data, mime_type=i.media_type) for i in images]
            contents = [*parts, prompt]
        response = self._client.models.generate_content(
            model=model, contents=contents, config=self._types.GenerateContentConfig(**config)
        )
        usage = response.usage_metadata
        candidates = getattr(response, "candidates", None) or []
        finish = candidates[0].finish_reason if candidates else None
        return RawResponse(
            text=response.text or "",
            model=getattr(response, "model_version", None) or model,
            input_tokens=(usage.prompt_token_count or 0) if usage else 0,
            # Thinking tokens are billed as output; include them for an honest cost account.
            output_tokens=((usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0))
            if usage
            else 0,
            cached_tokens=(usage.cached_content_token_count or 0) if usage else 0,
            truncated=finish == self._types.FinishReason.MAX_TOKENS,
        )

    def _is_transient(self, exc: BaseException) -> bool:
        import httpx
        from google.genai import errors

        if isinstance(exc, errors.APIError):
            return exc.code == 429 or (isinstance(exc.code, int) and exc.code >= 500)
        return isinstance(exc, (httpx.TimeoutException, httpx.TransportError, TimeoutError))
