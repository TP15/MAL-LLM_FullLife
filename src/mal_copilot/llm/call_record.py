"""Prompt transparency (D-050): what exactly was sent to a model, and what came back.

Every model call that belongs to a run (and every judge call of the evaluation) is stored as one JSON
blob - system prompt, prompt, the JSON schema of a structured call, the image types of a vision call, and
the raw answer or the error. The LCO keeps only the reference + sha256 in the token-ledger entry; the
content lives in blob storage like every artifact. API keys are never part of a prompt, so a call record
holds none; image bytes are not stored (only media type and size).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, Field

from mal_copilot.llm.base import CallContext, ImageInput
from mal_copilot.storage.base import BlobRef, BlobStore

MEDIA_TYPE = "application/json"
KIND = "llm_call"


class ImageInfo(BaseModel):
    media_type: str
    size_bytes: int


class CallRecord(BaseModel):
    """One model call. No timestamp, so the same call gives the same blob (content-addressed)."""

    kind: str = KIND
    provider: str
    model: str | None = None
    purpose: str
    stage: str | None = None
    attempt: int = 1
    temperature: float | None = None
    max_output_tokens: int | None = None
    system: str
    prompt: str
    schema_name: str | None = None
    #: the schema as sent to the provider (portable subset)
    response_schema: dict[str, Any] | None = None
    images: list[ImageInfo] = Field(default_factory=list)
    response: str | None = None
    error: str | None = None


def build_record(
    *,
    provider: str,
    ctx: CallContext,
    kwargs: dict[str, Any],
    response: str | None,
    error: BaseException | None,
    model: str | None = None,
) -> CallRecord:
    schema = kwargs.get("schema")
    response_schema: dict[str, Any] | None = None
    if isinstance(schema, type) and issubclass(schema, BaseModel):
        from mal_copilot.llm.schema_utils import portable_schema

        try:
            response_schema = portable_schema(schema)
        except Exception:  # transparency must never break a call
            response_schema = None
    images: Sequence[ImageInput] = kwargs.get("images") or ()
    return CallRecord(
        provider=provider,
        model=model or kwargs.get("model"),
        purpose=ctx.purpose,
        stage=getattr(ctx.stage, "value", ctx.stage),
        attempt=ctx.attempt,
        temperature=kwargs.get("temperature"),
        max_output_tokens=ctx.max_output_tokens,
        system=str(kwargs.get("system", "")),
        prompt=str(kwargs.get("prompt", "")),
        schema_name=schema.__name__ if isinstance(schema, type) else None,
        response_schema=response_schema,
        images=[ImageInfo(media_type=i.media_type, size_bytes=len(i.data)) for i in images],
        response=response,
        error=None if error is None else f"{type(error).__name__}: {str(error)[:1000]}",
    )


def put_record(blobs: BlobStore, owner: str, record: CallRecord) -> BlobRef:
    data = json.dumps(record.model_dump(mode="json"), indent=1, ensure_ascii=False).encode("utf-8")
    return blobs.put(owner, None, data, MEDIA_TYPE, "json")


def read_record(blobs: BlobStore, uri: str, sha256: str) -> CallRecord:
    return CallRecord.model_validate_json(blobs.get(uri, sha256))
