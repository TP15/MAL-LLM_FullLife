"""Construct the configured LLM client.

``build_llm(settings, repo)`` returns the provider client selected by ``MALC_LLM_PROVIDER``,
optionally wrapped by the fixture recorder (``MALC_RECORD_FIXTURES_DIR``) and - when a repository is
given - by the token ledger. This is the only place where provider classes are instantiated.
"""

from __future__ import annotations

from typing import Any, NoReturn

from mal_copilot.config import Settings
from mal_copilot.errors import MalCopilotError
from mal_copilot.llm.base import CallContext, LLMClient
from mal_copilot.storage.base import BlobStore
from mal_copilot.storage.repository import LCORepository


class LLMNotConfigured(MalCopilotError):
    """No credentials for the selected provider (HTTP 422): the user has to enter an API key."""

    code = "LLM_NOT_CONFIGURED"


def has_credentials(settings: Settings, provider: str) -> bool:
    """Whether the server itself can call ``provider`` (service account or a configured key)."""
    if provider == "fake":
        return True
    if provider == "gemini":
        return settings.gemini_use_vertex or settings.gemini_api_key is not None
    if provider == "anthropic":
        return settings.anthropic_use_vertex or settings.anthropic_api_key is not None
    return settings.openai_api_key is not None


class UnconfiguredLLMClient:
    """Stand-in for a provider without credentials.

    The service must start without server-side keys when users bring their own (D-029): only an
    actual LLM call fails, with a message that tells the user what to do.
    """

    def __init__(self, provider: str) -> None:
        self.provider = provider

    def _fail(self) -> NoReturn:
        raise LLMNotConfigured(
            f"no API key for {self.provider}: enter one in the settings (gear icon) of the web UI, "
            "or configure server-side credentials"
        )

    def generate_structured(self, **_: Any) -> NoReturn:
        self._fail()

    def generate_text(self, **_: Any) -> NoReturn:
        self._fail()


def build_provider(settings: Settings) -> LLMClient:
    name = settings.llm_provider
    if not has_credentials(settings, name):
        return UnconfiguredLLMClient(name)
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


def build_llm(
    settings: Settings, repo: LCORepository | None = None, blobs: BlobStore | None = None
) -> LLMClient:
    client: LLMClient = build_provider(settings)
    if settings.record_fixtures_dir:
        from mal_copilot.llm.recording import RecordingLLMClient

        client = RecordingLLMClient(client, settings.record_fixtures_dir)
    if repo is not None:
        from mal_copilot.llm.fake import FakeLLMClient
        from mal_copilot.llm.ledger import LedgerLLMClient

        if isinstance(client, FakeLLMClient):
            client.earlier_calls = lambda ctx: earlier_calls(repo, ctx)

        client = LedgerLLMClient(client, repo, blobs if settings.record_prompts else None)
    return client


def earlier_calls(repo: LCORepository, ctx: CallContext) -> int:
    """Successful ledger entries of the run with the same stage, purpose and attempt (D-055)."""
    if ctx.run_id is None:
        return 0
    return sum(
        1
        for e in repo.get_run(ctx.run_id).token_ledger
        if e.succeeded and e.stage == ctx.stage and e.purpose == ctx.purpose and e.attempt == ctx.attempt
    )
