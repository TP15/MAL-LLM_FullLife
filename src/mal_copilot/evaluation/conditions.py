"""Conditions: factor levels -> settings of an evaluation run (FR-7 - FR-11).

A condition only changes configuration; copilots, validators and the LCO are those of a normal run.
The overrides are applied to a copy of the settings and never affect normal runs (NFR-1).
"""

from __future__ import annotations

import itertools
import re
from typing import Any

from pydantic import SecretStr

from mal_copilot.config import DEFAULT_MODELS, Settings
from mal_copilot.evaluation.models import Condition, ExperimentSpec

_REPAIR = re.compile(r"^(?P<n>\d+)(-(?P<strategy>patch|full))?$")


def resolve_provider(level: str, settings: Settings) -> str:
    """Provider of a factor level; "main" is the evaluation's main provider (D-071), or fake when offline."""
    if level != "main":
        return level
    return "fake" if settings.llm_provider == "fake" else settings.eval_main_provider


def generator_models(provider: str, settings: Settings) -> dict[str, str]:
    """Main and cheap model of ``provider`` as configured (the server's choice for its own provider)."""
    if provider != "fake" and provider == settings.eval_main_provider:
        # the pinned models of the evaluation (D-071, D-076), whatever provider ordinary runs use
        return {"main": settings.eval_main_model, "cheap": settings.eval_cheap_model}
    if provider == settings.llm_provider:
        return {"main": settings.main_model(), "cheap": settings.cheap_model()}
    main, cheap = DEFAULT_MODELS[provider]
    return {"main": main, "cheap": cheap}


def parse_repair(level: str) -> tuple[int | None, str | None]:
    if level == "default":
        return None, None
    match = _REPAIR.match(level)
    if match is None:
        raise ValueError(f"repair level {level!r}: use 'default', '<n>', '<n>-patch' or '<n>-full'")
    return int(match["n"]), match["strategy"]


def expand_conditions(spec: ExperimentSpec, settings: Settings) -> list[Condition]:
    """Cartesian product of the factor levels; the ID names the varying factors only."""
    f = spec.factors
    axes: list[tuple[str, list[Any]]] = [
        ("provider", [resolve_provider(p, settings) for p in f.provider]),
        ("model", list(f.model)),
        ("pipeline", list(f.pipeline)),
        ("repair", list(f.repair)),
        ("retrieval", list(f.retrieval)),
        ("context_mode", list(f.context_mode)),
    ]
    varying = [name for name, levels in axes if len(levels) > 1]
    conditions = []
    for combo in itertools.product(*(levels for _, levels in axes)):
        values = dict(zip((name for name, _ in axes), combo, strict=True))
        budget, strategy = parse_repair(values["repair"])
        label = "/".join(str(values[name]) for name in varying) or "default"
        provider = values["provider"]
        pinned = spec.models.get(provider) if values["model"] == "main" else None
        conditions.append(
            Condition(
                id=label,
                provider=provider,
                model=pinned or generator_models(provider, settings)[values["model"]],
                pipeline=values["pipeline"],
                repair_budget=budget,
                repair_strategy=strategy,
                retrieval=values["retrieval"],
                context_mode=values["context_mode"],
            )
        )
    return conditions


def key_update(provider: str, key: SecretStr | None) -> dict[str, Any]:
    """Settings update for a per-request API key (UI spec §10, FR-35); never stored."""
    if key is None:
        return {}
    update: dict[str, Any] = {"record_fixtures_dir": None}
    if provider == "gemini":
        update |= {"gemini_api_key": key, "gemini_use_vertex": False}
    elif provider == "anthropic":
        update |= {"anthropic_api_key": key, "anthropic_use_vertex": False}
    elif provider == "openai":
        update["openai_api_key"] = key
    return update


def settings_for_condition(
    base: Settings,
    condition: Condition,
    keys: dict[str, SecretStr] | None = None,
    fixtures_dir: str | None = None,
) -> Settings:
    models = generator_models(condition.provider, base)
    update: dict[str, Any] = {
        "llm_provider": condition.provider,
        "model_main": condition.model or models["main"],
        "model_cheap": models["cheap"],
        "context_mode": condition.context_mode,
        "record_fixtures_dir": None,  # answers are captured per unit instead (FR-18)
    }
    if condition.repair_budget is not None:
        update["max_retries"] = condition.repair_budget
    if condition.repair_strategy is not None:
        update["retry_strategy"] = condition.repair_strategy
    if condition.retrieval == "off":
        update["rag_index_path"] = None
    if condition.provider == "fake":
        update["fake_fixtures_dir"] = fixtures_dir
    update |= key_update(condition.provider, (keys or {}).get(condition.provider))
    return base.model_copy(update=update)


def redact(text: str, keys: dict[str, SecretStr] | None) -> str:
    """Remove per-request keys from a message that is stored or returned (FR-35)."""
    for key in (keys or {}).values():
        secret = key.get_secret_value()
        if secret:
            text = text.replace(secret, "***")
    return text
