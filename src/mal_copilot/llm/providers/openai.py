"""OpenAI models via the official ``openai`` SDK (Responses API).

Authentication: an API key (``MALC_OPENAI_API_KEY``, from Secret Manager on Google Cloud).
Structured output is enforced (D-067): ``text.format = {type: json_schema, strict: true}`` with a strict
variant of the shared portable schema. Strict mode needs every property in ``required``; properties that
the portable schema leaves optional become nullable, and the nulls the model must then write for them are
removed again before Pydantic validates the answer (so their defaults apply). Only a schema that strict
mode cannot express (a free-form object), or a request OpenAI rejects as an invalid schema, falls back to
``strict: false``; the fallback is logged.
"""

from __future__ import annotations

import base64
import copy
import json
import logging
from collections.abc import Sequence
from typing import Any

from mal_copilot.llm.base import ImageInput, ProviderClient, RawResponse

log = logging.getLogger(__name__)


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
        strict = strict_schema(json_schema) if json_schema is not None else None
        if json_schema is not None:
            request["text"] = {
                "format": {
                    "type": "json_schema",
                    "name": schema_name[:64],
                    "schema": strict if strict is not None else json_schema,
                    "strict": strict is not None,
                }
            }
            if strict is None:
                log.warning("openai: schema %s cannot be strict; structured output not enforced", schema_name)
        response, enforced = self._create(request, json_schema, schema_name)
        usage = response.usage
        cached = 0
        if usage is not None and usage.input_tokens_details is not None:
            cached = usage.input_tokens_details.cached_tokens or 0
        text = response.output_text or ""
        if enforced and json_schema is not None:
            text = drop_added_nulls(text, json_schema)
        return RawResponse(
            text=text,
            model=response.model or model,
            input_tokens=usage.input_tokens if usage else 0,
            output_tokens=usage.output_tokens if usage else 0,
            cached_tokens=cached,
            truncated=response.status == "incomplete"
            and response.incomplete_details is not None
            and response.incomplete_details.reason == "max_output_tokens",
        )

    def _create(
        self, request: dict[str, Any], json_schema: dict[str, Any] | None, schema_name: str
    ) -> tuple[Any, bool]:
        """The response and whether strict structured output was in force."""
        import openai

        fmt = request.get("text", {}).get("format", {})
        try:
            return self._client.responses.create(**request), bool(fmt.get("strict"))
        except openai.BadRequestError as exc:
            if not fmt.get("strict") or "schema" not in str(exc).lower():
                raise
            log.warning("openai rejected the strict schema %s (%s); retrying non-strict", schema_name, exc)
            request = request | {"text": {"format": fmt | {"schema": json_schema, "strict": False}}}
            return self._client.responses.create(**request), False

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


# ---- strict structured output (D-067) ------------------------------------------------------------------


def _is_object(node: dict[str, Any]) -> bool:
    kind = node.get("type")
    return kind == "object" or (isinstance(kind, list) and "object" in kind)


def _nullable(node: dict[str, Any]) -> dict[str, Any]:
    out = dict(node)
    kind = out.get("type")
    if isinstance(kind, str):
        out["type"] = [kind, "null"]
    elif isinstance(kind, list) and "null" not in kind:
        out["type"] = [*kind, "null"]
    elif "anyOf" in out and not any(o.get("type") == "null" for o in out["anyOf"]):
        out["anyOf"] = [*out["anyOf"], {"type": "null"}]
    if "enum" in out and None not in out["enum"]:
        out["enum"] = [*out["enum"], None]
    return out


def strict_schema(schema: dict[str, Any]) -> dict[str, Any] | None:
    """Strict-mode variant of a portable schema, or ``None`` if strict mode cannot express it."""
    ok = True

    def walk(node: Any) -> Any:
        nonlocal ok
        if isinstance(node, list):
            return [walk(v) for v in node]
        if not isinstance(node, dict):
            return node
        out = {k: (v if k in ("enum", "const") else walk(v)) for k, v in node.items()}
        if "properties" in out and isinstance(out["properties"], dict):
            required = set(out.get("required", []))
            out["properties"] = {
                name: sub if name in required else _nullable(sub) for name, sub in out["properties"].items()
            }
            out["required"] = list(out["properties"])
            out["additionalProperties"] = False
        elif _is_object(out):
            ok = False  # free-form object (dict[str, X]): strict mode needs named properties
        return out

    result = walk(copy.deepcopy(schema))
    return result if ok and _is_object(result) else None


def _drop(value: Any, node: dict[str, Any]) -> Any:
    if isinstance(value, dict) and isinstance(node.get("properties"), dict):
        required = set(node.get("required", []))
        out = {}
        for key, sub in value.items():
            spec = node["properties"].get(key)
            if sub is None and spec is not None and key not in required:
                continue  # null written only because strict mode made the property mandatory
            out[key] = _drop(sub, spec) if isinstance(spec, dict) else sub
        return out
    if isinstance(value, list) and isinstance(node.get("items"), dict):
        return [_drop(v, node["items"]) for v in value]
    if isinstance(node.get("anyOf"), list):
        for option in node["anyOf"]:
            if isinstance(option, dict) and (
                (isinstance(value, dict) and "properties" in option)
                or (isinstance(value, list) and "items" in option)
            ):
                return _drop(value, option)
    return value


def drop_added_nulls(text: str, schema: dict[str, Any]) -> str:
    """Remove the nulls of properties that are optional in ``schema`` (the non-strict original)."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return text
    return json.dumps(_drop(data, schema), ensure_ascii=False)
