"""Settings changed in the running tool (D-074): ``/v1/settings``.

``GET`` lists every editable setting with its start value (environment / defaults) and its current value,
``PUT`` stores overrides (``null`` returns a setting to its start value), ``DELETE`` removes all overrides.
Every other route receives services built with the current overrides through :func:`configured`.
"""

from __future__ import annotations

import json
import threading
from typing import Any

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field

from mal_copilot.api.project_routes import kv_for
from mal_copilot.pipeline import Copilots, with_settings
from mal_copilot.runtime_settings import RuntimeSettingsStore, apply, changes_llm, describe

_STORES: dict[int, RuntimeSettingsStore] = {}
_EFFECTIVE: dict[int, tuple[str, Copilots]] = {}
_LOCK = threading.Lock()


class SettingsBody(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    actor: str | None = Field(default=None, max_length=120)


def store_for(c: Copilots) -> RuntimeSettingsStore:
    """One overrides store per repository (it lives in the same key-value storage as projects)."""
    key = id(c.repo)
    with _LOCK:
        if key not in _STORES:
            _STORES[key] = RuntimeSettingsStore(kv_for(c))
        return _STORES[key]


def effective(c: Copilots) -> Copilots:
    """Services of ``c`` with the stored overrides applied (cached until the overrides change)."""
    overrides = store_for(c).overrides()
    if not overrides:
        return c
    fingerprint = json.dumps(overrides, sort_keys=True, default=str)
    with _LOCK:
        cached = _EFFECTIVE.get(id(c))
        if cached is not None and cached[0] == fingerprint:
            return cached[1]
    settings = apply(c.settings, overrides)
    result = with_settings(c, settings, keep_llm=not changes_llm(c.settings, settings))
    with _LOCK:
        _EFFECTIVE[id(c)] = (fingerprint, result)
    return result


def configured(copilots_dependency: Any) -> Any:
    """A dependency that returns the services of ``copilots_dependency`` with the current overrides."""

    def dependency(c: Copilots = Depends(copilots_dependency)) -> Copilots:
        return effective(c)

    return dependency


def install(app: FastAPI, copilots_dependency: Any) -> None:
    C = Depends(copilots_dependency)  # the start configuration: the base of every override

    def response(c: Copilots, document: dict[str, Any] | None = None) -> dict[str, Any]:
        store = store_for(c)
        doc = document if document is not None else store.document()
        return describe(c.settings, store.overrides(), doc)

    @app.get("/v1/settings")
    def get_settings_view(c: Copilots = C) -> dict[str, Any]:
        return response(c)

    @app.put("/v1/settings")
    def put_settings(body: SettingsBody, c: Copilots = C) -> dict[str, Any]:
        return response(c, store_for(c).update(body.values, body.actor))

    @app.delete("/v1/settings")
    def reset_settings(c: Copilots = C) -> dict[str, Any]:
        return response(c, store_for(c).reset(None))
