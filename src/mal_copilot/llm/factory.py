"""Construct the configured LLM client.

``build_llm(settings, repo)`` returns the provider client selected by ``MALC_LLM_PROVIDER``,
optionally wrapped by the fixture recorder (``MALC_RECORD_FIXTURES_DIR``) and - when a repository is
given - by the token ledger. This is the only place where provider classes are instantiated.
"""

from __future__ import annotations

from mal_copilot.config import Settings
from mal_copilot.llm.base import LLMClient
from mal_copilot.storage.repository import LCORepository


def build_provider(settings: Settings) -> LLMClient:
    name = settings.llm_provider
    common = {
        "timeout_s": settings.llm_timeout_s,
        "transport_attempts": settings.llm_transport_attempts,
        "max_output_tokens": settings.llm_max_output_tokens,
        "default_temperature": settings.temperature,
    }

    def secret(value: object) -> str | None:
        return value.get_secret_value() if value is not None else None  # type: ignore[attr-defined]

    if name == "gemini":
        from mal_copilot.llm.providers.gemini import GeminiClient

        return GeminiClient(
            settings.main_model(),
            use_vertex=settings.gemini_use_vertex,
            project=settings.vertex_project,
            location=settings.vertex_location,
            api_key=secret(settings.gemini_api_key),
            **common,
        )
    if name == "anthropic":
        from mal_copilot.llm.providers.anthropic import AnthropicClient

        return AnthropicClient(
            settings.main_model(),
            api_key=secret(settings.anthropic_api_key),
            use_vertex=settings.anthropic_use_vertex,
            project=settings.vertex_project,
            location=settings.vertex_location,
            effort=settings.anthropic_effort,
            refusal_fallback=settings.anthropic_refusal_fallback,
            **common,
        )
    if name == "openai":
        from mal_copilot.llm.providers.openai import OpenAIClient

        return OpenAIClient(
            settings.main_model(),
            api_key=secret(settings.openai_api_key),
            **common,
        )
    if name == "fake":
        from mal_copilot.llm.fake import FakeLLMClient

        return FakeLLMClient(fixtures_dir=settings.fake_fixtures_dir)
    raise ValueError(f"unknown LLM provider {name!r}")


def build_llm(settings: Settings, repo: LCORepository | None = None) -> LLMClient:
    client: LLMClient = build_provider(settings)
    if settings.record_fixtures_dir:
        from mal_copilot.llm.recording import RecordingLLMClient

        client = RecordingLLMClient(client, settings.record_fixtures_dir)
    if repo is not None:
        from mal_copilot.llm.ledger import LedgerLLMClient

        client = LedgerLLMClient(client, repo)
    return client
