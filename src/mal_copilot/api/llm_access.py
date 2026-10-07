"""Per-request LLM selection for the web UI (UI spec §5 and §10, ADR D-029).

The UI lets the supervisor choose a provider and models and enter an API key per provider. The
choice travels with every request that may call an LLM, in four headers::

    X-LLM-Provider     gemini | anthropic | openai (| fake in the offline demo)
    X-LLM-Model        main model   (must be in the allow-list, ``MALC_LLM_ALLOWED_MODELS``)
    X-LLM-Light-Model  light model  (digests, glossary, inventory, rationale)
    X-LLM-Api-Key      the user's key for that provider (optional if the server has credentials)

The key is used for this request only: it lives in a per-request copy of the settings, is never
written to the LCO, the token ledger (which records provider and model) or a log, and is redacted
from error messages. Without the headers the server-side configuration applies (D-005).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import SecretStr

from mal_copilot.config import DEFAULT_MODELS, Settings
from mal_copilot.errors import MalCopilotError

PROVIDERS = ("gemini", "openai", "anthropic")
LABELS = {"gemini": "Gemini", "openai": "OpenAI", "anthropic": "Anthropic", "fake": "Offline demo (fake)"}
KEY_HELP = {
    "gemini": "https://aistudio.google.com/apikey",
    "openai": "https://platform.openai.com/api-keys",
    "anthropic": "https://console.anthropic.com/settings/keys",
}


class LLMSelectionRejected(MalCopilotError):
    """The requested provider or model is not allowed on this server (HTTP 422)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, "LLM_SELECTION_REJECTED")


@dataclass(frozen=True)
class LLMSelection:
    provider: str
    main_model: str | None = None
    light_model: str | None = None
    api_key: SecretStr | None = None

    def __repr__(self) -> str:  # never show the key, e.g. in tracebacks
        return f"LLMSelection({self.provider!r}, {self.main_model!r}, {self.light_model!r}, key=***)"


def selection_from_headers(headers: Mapping[str, str]) -> LLMSelection | None:
    provider = (headers.get("x-llm-provider") or "").strip().lower()
    if not provider:
        return None
    key = (headers.get("x-llm-api-key") or "").strip()
    return LLMSelection(
        provider=provider,
        main_model=(headers.get("x-llm-model") or "").strip() or None,
        light_model=(headers.get("x-llm-light-model") or "").strip() or None,
        api_key=SecretStr(key) if key else None,
    )


def _providers(settings: Settings) -> list[str]:
    return [*PROVIDERS, "fake"] if settings.llm_provider == "fake" else list(PROVIDERS)


def server_credentials(settings: Settings, provider: str) -> bool:
    """Whether the server can call ``provider`` without a key from the user."""
    if provider == "fake":
        return True
    if provider == "gemini":
        return settings.gemini_use_vertex or settings.gemini_api_key is not None
    if provider == "anthropic":
        return settings.anthropic_use_vertex or settings.anthropic_api_key is not None
    return settings.openai_api_key is not None


def catalogue(settings: Settings) -> dict[str, Any]:
    """Response of ``GET /v1/llm/models``: selectable providers and models (no secrets)."""
    return {
        "client_selection": settings.client_llm_selection,
        "default": {
            "provider": settings.llm_provider,
            "main_model": settings.main_model(),
            "light_model": settings.cheap_model(),
        },
        "providers": [
            {
                "id": p,
                "label": LABELS[p],
                "models": settings.allowed_models(p),
                "default_main": DEFAULT_MODELS[p][0],
                "default_light": DEFAULT_MODELS[p][1],
                "server_credentials": server_credentials(settings, p),
                "key_help_url": KEY_HELP.get(p),
            }
            for p in _providers(settings)
        ],
    }


def settings_for(settings: Settings, selection: LLMSelection) -> Settings:
    """Per-request copy of the settings for ``selection`` (validated against the allow-list)."""
    if not settings.client_llm_selection:
        raise LLMSelectionRejected("this server does not accept a client-side model selection")
    if selection.provider not in _providers(settings):
        raise LLMSelectionRejected(f"unknown or disabled provider '{selection.provider}'")
    allowed = settings.allowed_models(selection.provider)
    main = selection.main_model or DEFAULT_MODELS[selection.provider][0]
    light = selection.light_model or DEFAULT_MODELS[selection.provider][1]
    for model in (main, light):
        if model not in allowed and model not in DEFAULT_MODELS[selection.provider]:
            raise LLMSelectionRejected(f"model '{model}' is not allowed for {selection.provider}: {allowed}")
    update: dict[str, Any] = {"llm_provider": selection.provider, "model_main": main, "model_cheap": light}
    if selection.api_key is not None:
        if selection.provider == "gemini":
            update |= {"gemini_api_key": selection.api_key, "gemini_use_vertex": False}
        elif selection.provider == "anthropic":
            update |= {"anthropic_api_key": selection.api_key, "anthropic_use_vertex": False}
        elif selection.provider == "openai":
            update["openai_api_key"] = selection.api_key
    # Fixture recording would write the user's prompts to the server's disk: never for client keys.
    if selection.api_key is not None:
        update["record_fixtures_dir"] = None
    return settings.model_copy(update=update)


def redact(text: str, selection: LLMSelection | None) -> str:
    """Remove the request's key from a message (provider errors sometimes echo request data)."""
    if selection is None or selection.api_key is None:
        return text
    key = selection.api_key.get_secret_value()
    return text.replace(key, "***") if key else text
