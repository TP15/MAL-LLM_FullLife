"""Settings changed in the running tool instead of environment variables (D-074).

The environment (``MALC_*``, ``.env``) still provides the *start* configuration. Every value that is not
needed to start the service or that would be unsafe to set from a browser can be overridden in the UI
(``/v1/settings``). Overrides are stored as one JSON document in the key-value storage of the service
(``settings/runtime.json``, D-015: no database), so they survive a restart and are shared by every
process that uses the same storage. An override always wins over the environment; removing it returns
to the environment's value.

Not editable here, on purpose:

* where the service stores its data (``storage_backend``, ``local_data_dir``, ``gcs_*``) - the overrides
  themselves live there;
* secrets (API keys, GitHub token, access code) - keys are entered per browser in the model settings and
  sent per request (D-029); the server never stores a key it received from a browser;
* server file paths (``malc_path``, ``rag_index_path``, fixture, evaluation and documentation folders) - a
  browser must not point the server at arbitrary files;
* security switches of the deployment (``client_llm_selection``, ``cors_origins``, ``frontend_dist``,
  ``env``).
"""

from __future__ import annotations

import json
import threading
import time
import types
import typing
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, TypeAdapter, ValidationError

from mal_copilot.config import Caps, Settings
from mal_copilot.errors import MalCopilotError
from mal_copilot.storage.kv import KeyValueStore

KEY = "settings/runtime.json"
CAPS_PREFIX = "caps."

Kind = Literal["bool", "int", "float", "str", "choice", "json"]


class SettingsRejected(MalCopilotError):
    """A value of ``PUT /v1/settings`` is unknown or invalid (HTTP 422)."""

    def __init__(self, message: str, errors: dict[str, str] | None = None) -> None:
        super().__init__(message, "SETTINGS_REJECTED")
        self.errors = errors or {}


@dataclass(frozen=True)
class Field:
    key: str
    group: str
    label: str
    help: str = ""
    minimum: float | None = None
    maximum: float | None = None
    #: The value is used by the LLM client: a change builds a new client (otherwise the old one is kept).
    llm: bool = False


G_LLM = "Models (server default)"
G_PROVIDER = "Provider access"
G_STAGES = "Stage behaviour"
G_BASE = "Base languages"
G_SIM = "Simulation and analysis"
G_EVAL = "Evaluation"
G_CAPS = "Length caps"

FIELDS: tuple[Field, ...] = (
    # --- models -------------------------------------------------------------------------------------
    Field(
        "llm_provider", G_LLM, "Default provider", "Used when the browser sends no model selection.", llm=True
    ),
    Field("model_main", G_LLM, "Default main model", "Empty = the provider's default main model.", llm=True),
    Field(
        "model_cheap", G_LLM, "Default light model", "Empty = the provider's default light model.", llm=True
    ),
    Field(
        "image_model",
        G_LLM,
        "Image model",
        "Model that describes uploaded images; empty = main model.",
        llm=True,
    ),
    Field("temperature", G_LLM, "Temperature", "Empty = the provider's default.", 0, 2, llm=True),
    Field("llm_timeout_s", G_LLM, "Timeout per call (s)", "", 1, llm=True),
    Field(
        "llm_transport_attempts",
        G_LLM,
        "Transport attempts",
        "Retries of a failed network call.",
        1,
        20,
        llm=True,
    ),
    Field("llm_max_output_tokens", G_LLM, "Max output tokens", "", 256, llm=True),
    Field(
        "llm_max_output_tokens_language",
        G_LLM,
        "Max output tokens (language)",
        "Budget of the stage-1 generation, repair and refinement calls (D-038).",
        256,
        llm=True,
    ),
    Field("record_prompts", G_LLM, "Record prompts", "Store every model call as a blob (D-050).", llm=True),
    Field(
        "llm_allowed_models",
        G_LLM,
        "Allowed models",
        'Per provider, e.g. {"gemini": ["gemini-3.1-pro-preview"]}. Empty = defaults plus extras (D-056).',
    ),
    # --- provider access ----------------------------------------------------------------------------
    Field(
        "gemini_use_vertex",
        G_PROVIDER,
        "Gemini through Vertex AI",
        "Off = Gemini Developer API with a key (D-036). A browser key always uses the Developer API.",
        llm=True,
    ),
    Field(
        "vertex_project", G_PROVIDER, "Vertex AI project", "Empty = the project of the credentials.", llm=True
    ),
    Field("vertex_location", G_PROVIDER, "Vertex AI location", "", llm=True),
    Field("anthropic_use_vertex", G_PROVIDER, "Claude through Vertex AI", "", llm=True),
    Field("anthropic_effort", G_PROVIDER, "Claude effort", "", llm=True),
    Field("anthropic_refusal_fallback", G_PROVIDER, "Claude refusal fallback", "", llm=True),
    # --- stage behaviour ----------------------------------------------------------------------------
    Field("max_retries", G_STAGES, "Repair attempts", "Validator-driven repairs per stage.", 0, 20),
    Field("retry_strategy", G_STAGES, "Repair strategy", "patch = targeted fix, full = regenerate."),
    Field("patch_failures_before_full", G_STAGES, "Patch failures before full", "", 0, 20),
    Field("malc_timeout_s", G_STAGES, "malc timeout (s)", "", 1),
    Field("rag_top_k", G_STAGES, "CAPEC retrieval top-k", "", 0, 50),
    Field("tokens_per_char", G_STAGES, "Tokens per character", "Estimate for context budgets.", 0.01, 4),
    Field(
        "inventory_quote_min_similarity",
        G_STAGES,
        "Inventory quote similarity",
        "Stage 2: 1.0 = exact quotes only (D-035).",
        0,
        1,
    ),
    Field("image_max_bytes", G_STAGES, "Largest image (bytes)", "", 1),
    # --- base languages -----------------------------------------------------------------------------
    Field("base_language_max_files", G_BASE, "Max files", "", 1),
    Field("base_language_max_bytes", G_BASE, "Max bytes", "", 1),
    Field("base_language_timeout_s", G_BASE, "Timeout (s)", "", 1),
    Field("base_language_prompt_max_chars", G_BASE, "Prompt max characters", "", 1000),
    # --- simulation and analysis --------------------------------------------------------------------
    Field("sim_max_iterations", G_SIM, "Max simulation iterations", "", 1),
    Field("sim_max_horizon", G_SIM, "Max simulation horizon", "", 0),
    Field("analysis_max_cut_size", G_SIM, "Largest defense set searched", "", 1, 5),
    Field("analysis_max_path_hops", G_SIM, "Longest path (edges)", "", 1, 50),
    Field("analysis_max_paths", G_SIM, "Paths per query", "", 1, 500),
    # --- evaluation ---------------------------------------------------------------------------------
    Field(
        "eval_expert_alignment",
        G_EVAL,
        "ExPerT alignment",
        "combined = one call over all matched evidence (D-066); per_pair = one call per pair (FR-22).",
    ),
    Field(
        "eval_judge_models",
        G_EVAL,
        "Judge models",
        'Per judge, e.g. {"anthropic": "claude-opus-5-5"}. Empty = the provider\'s main model.',
    ),
    Field("eval_main_provider", G_EVAL, "Main provider", 'Provider of the factor level "main" (D-071).'),
    Field("eval_main_model", G_EVAL, "Main model", 'Model of the factor level "main" (D-070, D-071).'),
    Field("eval_cheap_model", G_EVAL, "Cheap model", 'Model of the factor level "cheap" (Q3, D-076).'),
    Field("eval_judge_temperature", G_EVAL, "Judge temperature", "Empty for models that reject one.", 0, 2),
    Field(
        "eval_judge_temperatures",
        G_EVAL,
        "Judge temperature per judge",
        'Overrides the judge temperature, e.g. {"openai": null} for models that reject one.',
    ),
    Field("eval_concurrency", G_EVAL, "Parallel units per provider", 'e.g. {"gemini": 4}.'),
    Field(
        "eval_prices", G_EVAL, "Prices per million tokens", 'e.g. {"gemini-3.1-pro-preview": [2.0, 12.0]}.'
    ),
    Field("eval_stale_after_s", G_EVAL, "Interrupted after (s)", "Heartbeat age of an experiment.", 10),
    Field("eval_log_max", G_EVAL, "Activity-log lines", "", 10),
    # --- caps ---------------------------------------------------------------------------------------
    *(
        Field(f"{CAPS_PREFIX}{name}", G_CAPS, name.replace("_", " ").capitalize(), "", 1)
        for name in Caps.model_fields
    ),
)

BY_KEY: dict[str, Field] = {f.key: f for f in FIELDS}

#: Settings that stay environment variables, with the reason shown in the UI.
ENV_ONLY: dict[str, str] = {
    "storage_backend": "where the service keeps its data (the overrides are stored there)",
    "local_data_dir": "where the service keeps its data",
    "gcs_bucket": "where the service keeps its data",
    "gcs_prefix": "where the service keeps its data",
    "gemini_api_key": "secret - enter keys per browser in the model settings",
    "anthropic_api_key": "secret - enter keys per browser in the model settings",
    "openai_api_key": "secret - enter keys per browser in the model settings",
    "github_token": "secret",
    "access_token": "secret of a public deployment",
    "client_llm_selection": "security switch of the deployment",
    "cors_origins": "security switch of the deployment",
    "frontend_dist": "server file path",
    "malc_path": "server file path",
    "rag_index_path": "server file path",
    "fake_fixtures_dir": "server file path",
    "demo_fixtures_dir": "server file path",
    "record_fixtures_dir": "server file path",
    "eval_dir": "server file path",
    "docs_dir": "server file path",
    "context_mode": "fixed per evaluation condition (D-045)",
    "eval_synchronous": "test switch",
    "env": "deployment target",
}


# ---- types ---------------------------------------------------------------------------------------


def _annotation(key: str) -> Any:
    if key.startswith(CAPS_PREFIX):
        return Caps.model_fields[key.removeprefix(CAPS_PREFIX)].annotation
    return Settings.model_fields[key].annotation


def _describe(annotation: Any) -> tuple[Kind, bool, list[Any] | None]:
    """UI kind, whether ``None`` is allowed, and the choices of a ``Literal``."""
    nullable = False
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        nullable = len(args) < len(typing.get_args(annotation))
        annotation = args[0]
    origin = typing.get_origin(annotation)
    if origin is Literal:
        return "choice", nullable, list(typing.get_args(annotation))
    if origin is dict or annotation is dict:
        return "json", nullable, None
    kinds: dict[Any, Kind] = {bool: "bool", int: "int", float: "float", str: "str"}
    return kinds.get(annotation, "json"), nullable, None


def _current(settings: Settings, key: str) -> Any:
    if key.startswith(CAPS_PREFIX):
        return getattr(settings.caps, key.removeprefix(CAPS_PREFIX))
    return getattr(settings, key)


def validate_value(key: str, value: Any) -> Any:
    """The value of ``key`` in its settings type; raises :class:`SettingsRejected`."""
    field = BY_KEY.get(key)
    if field is None:
        reason = ENV_ONLY.get(key)
        detail = f"stays an environment variable ({reason})" if reason else "is not a setting"
        raise SettingsRejected(f"'{key}' {detail}", {key: detail})
    annotation = _annotation(key)
    kind, nullable, _ = _describe(annotation)
    if isinstance(value, str) and kind != "str" and value.strip() == "" and nullable:
        value = None
    if kind == "str" and isinstance(value, str):
        value = value.strip() or (None if nullable else value)
    try:
        result = TypeAdapter(annotation).validate_python(value)
    except ValidationError as exc:
        message = "; ".join(e["msg"] for e in exc.errors())
        raise SettingsRejected(f"{key}: {message}", {key: message}) from None
    if isinstance(result, int | float) and not isinstance(result, bool):
        if field.minimum is not None and result < field.minimum:
            raise SettingsRejected(f"{key}: at least {field.minimum}", {key: f"at least {field.minimum}"})
        if field.maximum is not None and result > field.maximum:
            raise SettingsRejected(f"{key}: at most {field.maximum}", {key: f"at most {field.maximum}"})
    return result


def apply(settings: Settings, overrides: dict[str, Any]) -> Settings:
    """``settings`` with the stored overrides (unknown or invalid stored values are ignored)."""
    if not overrides:
        return settings
    top: dict[str, Any] = {}
    caps: dict[str, Any] = {}
    for key, raw in overrides.items():
        try:
            value = validate_value(key, raw)
        except SettingsRejected:
            continue  # a value of an older version: never block the service
        if key.startswith(CAPS_PREFIX):
            caps[key.removeprefix(CAPS_PREFIX)] = value
        else:
            top[key] = value
    if caps:
        top["caps"] = settings.caps.model_copy(update=caps)
    return settings.model_copy(update=top) if top else settings


def changes_llm(base: Settings, effective: Settings) -> bool:
    """Whether a setting used by the LLM client differs (then the client is rebuilt)."""
    return any(f.llm and _current(base, f.key) != _current(effective, f.key) for f in FIELDS)


def _json_value(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return value


def describe(
    base: Settings, overrides: dict[str, Any], document: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Response of ``GET /v1/settings``: every editable setting with its start and current value."""
    effective = apply(base, overrides)
    fields = []
    for f in FIELDS:
        kind, nullable, choices = _describe(_annotation(f.key))
        fields.append(
            {
                "key": f.key,
                "group": f.group,
                "label": f.label,
                "help": f.help,
                "kind": kind,
                "nullable": nullable,
                "choices": choices,
                "minimum": f.minimum,
                "maximum": f.maximum,
                "value": _json_value(_current(effective, f.key)),
                "start_value": _json_value(_current(base, f.key)),
                "overridden": f.key in overrides,
            }
        )
    meta = document or {}
    return {
        "fields": fields,
        "updated_at": meta.get("updated_at"),
        "updated_by": meta.get("updated_by"),
        "environment_only": [
            {"key": k, "env": f"MALC_{k.upper()}", "reason": r} for k, r in ENV_ONLY.items()
        ],
    }


# ---- storage -------------------------------------------------------------------------------------


class RuntimeSettingsStore:
    """The overrides document, cached for ``ttl_s`` seconds (other instances see a change after that)."""

    def __init__(self, kv: KeyValueStore, ttl_s: float = 10.0) -> None:
        self.kv = kv
        self.ttl_s = ttl_s
        self._lock = threading.Lock()
        self._cached: dict[str, Any] | None = None
        self._loaded_at = 0.0

    def document(self) -> dict[str, Any]:
        with self._lock:
            if self._cached is None or time.monotonic() - self._loaded_at > self.ttl_s:
                text = self.kv.read(KEY)
                try:
                    loaded = json.loads(text) if text else {}
                except json.JSONDecodeError:
                    loaded = {}
                self._cached = loaded if isinstance(loaded, dict) else {}
                self._loaded_at = time.monotonic()
            return self._cached

    def overrides(self) -> dict[str, Any]:
        values = self.document().get("values")
        return dict(values) if isinstance(values, dict) else {}

    def update(self, changes: dict[str, Any], actor: str | None) -> dict[str, Any]:
        """Merge ``changes`` (``None`` removes an override); all values are validated before writing."""
        errors: dict[str, str] = {}
        validated: dict[str, Any] = {}
        removed: set[str] = set()
        for key, value in changes.items():
            if value is None:  # back to the environment's value
                if key not in BY_KEY:
                    errors[key] = "is not a setting"
                removed.add(key)
                continue
            try:
                validated[key] = _json_value(validate_value(key, value))
            except SettingsRejected as exc:
                errors.update(exc.errors or {key: exc.message})
        if errors:
            raise SettingsRejected("some settings are not valid: " + ", ".join(sorted(errors)), errors)
        values = self.overrides()
        for key in removed:
            values.pop(key, None)
        values.update(validated)
        return self._write(values, actor)

    def reset(self, actor: str | None) -> dict[str, Any]:
        return self._write({}, actor)

    def _write(self, values: dict[str, Any], actor: str | None) -> dict[str, Any]:
        document = {
            "version": 1,
            "values": values,
            "updated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "updated_by": (actor or "").strip()[:120] or None,
        }
        with self._lock:
            self.kv.write(KEY, json.dumps(document, indent=2, sort_keys=True))
            self._cached = document
            self._loaded_at = time.monotonic()
        return document
