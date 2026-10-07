"""Pydantic model -> portable JSON schema for structured output.

The three providers accept different subsets of JSON Schema for constrained decoding. Rather than
maintaining three converters, :func:`portable_schema` produces one conservative schema that all of
them accept:

* ``$ref``/``$defs`` are inlined (Gemini rejects references in some versions),
* ``title``, ``default``, ``examples`` and string/number limits are removed (they are re-checked by
  Pydantic after the call, so nothing is lost),
* ``Optional[X]`` (``anyOf: [X, null]``) becomes ``X`` with ``"nullable"`` semantics expressed as
  ``type: [X, "null"]``,
* every object gets ``additionalProperties: false`` (required by Claude and OpenAI strict modes).

The helpers ``get_inlined_schema``, ``remove_key_recursive`` and ``simplify_optional_anyof`` keep the
names used by the original MAL-LLM implementation.
"""

from __future__ import annotations

import copy
from typing import Any

from pydantic import BaseModel

_DROP_KEYS = {
    "title",
    "default",
    "examples",
    "maxLength",
    "minLength",
    "pattern",
    "maximum",
    "minimum",
    "exclusiveMaximum",
    "exclusiveMinimum",
    "maxItems",
    "minItems",
    "format",
    "discriminator",
}


def get_inlined_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema of ``model`` with every ``$ref`` replaced by its definition."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolve(node: Any, depth: int = 0) -> Any:
        if depth > 50:
            raise ValueError("schema nesting too deep (recursive model?)")
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                merged = {**copy.deepcopy(defs[name]), **{k: v for k, v in node.items() if k != "$ref"}}
                return resolve(merged, depth + 1)
            return {k: resolve(v, depth + 1) for k, v in node.items()}
        if isinstance(node, list):
            return [resolve(v, depth + 1) for v in node]
        return node

    result: dict[str, Any] = resolve(schema)
    return result


def remove_key_recursive(node: Any, keys: set[str]) -> Any:
    """Remove all ``keys`` from every dictionary in ``node`` (not inside ``properties`` names)."""
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k == "properties" and isinstance(v, dict):
                out[k] = {name: remove_key_recursive(sub, keys) for name, sub in v.items()}
            elif k not in keys:
                out[k] = remove_key_recursive(v, keys)
        return out
    if isinstance(node, list):
        return [remove_key_recursive(v, keys) for v in node]
    return node


def simplify_optional_anyof(node: Any) -> Any:
    """Turn ``anyOf: [{type: X, ...}, {type: null}]`` into ``{type: [X, null], ...}``."""
    if isinstance(node, dict):
        node = {k: simplify_optional_anyof(v) for k, v in node.items()}
        options = node.get("anyOf")
        if isinstance(options, list) and len(options) == 2:
            non_null = [o for o in options if o.get("type") != "null"]
            if len(non_null) == 1 and isinstance(non_null[0].get("type"), str):
                merged = {k: v for k, v in node.items() if k != "anyOf"}
                merged.update(non_null[0])
                merged["type"] = [non_null[0]["type"], "null"]
                return merged
        return node
    if isinstance(node, list):
        return [simplify_optional_anyof(v) for v in node]
    return node


def _close_objects(node: Any) -> Any:
    if isinstance(node, dict):
        node = {k: _close_objects(v) for k, v in node.items()}
        is_object = node.get("type") == "object" or (
            isinstance(node.get("type"), list) and "object" in node["type"]
        )
        if is_object and "properties" in node:
            node["additionalProperties"] = False
            node.setdefault("required", list(node["properties"]))
        return node
    if isinstance(node, list):
        return [_close_objects(v) for v in node]
    return node


def portable_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Conservative JSON schema accepted by Gemini, Claude and OpenAI structured outputs."""
    schema = get_inlined_schema(model)
    schema = remove_key_recursive(schema, _DROP_KEYS)
    schema = simplify_optional_anyof(schema)
    result: dict[str, Any] = _close_objects(schema)
    return result
