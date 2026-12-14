"""Runtime configuration.

All tunable values of the prototype (storage backends, LLM provider and model IDs, retry limits and
the configurable length caps of D-003) are read from environment variables with the prefix
``MALC_`` or from a local ``.env`` file. Nothing in the code base hard-codes a model name: the
per-provider defaults below are configuration and can be overridden with ``MALC_MODEL_MAIN`` /
``MALC_MODEL_CHEAP``.

Example::

    MALC_LLM_PROVIDER=anthropic MALC_ANTHROPIC_API_KEY=... mal-copilot e2e --case cases/demo
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Provider = Literal["gemini", "anthropic", "openai", "fake"]

#: Default model IDs per provider: ``(main model, cheap model)``. The *main* model performs the
#: generation tasks (language, instance model, simulation config, report); the *cheap* model
#: performs auxiliary extraction tasks (rationale, glossary, digest, inventory). Model catalogues
#: change frequently - verify the IDs before an experiment and pin them in the experiment log.
#: Pinned judge models of a fresh deployment (D-070, D-071).
_EVAL_JUDGE_MODELS: dict[str, str] = {"openai": "gpt-5.5-2026-04-23"}

#: Judges whose models reject a temperature other than their default (D-067).
_NO_TEMPERATURE: dict[str, float | None] = {"openai": None}

DEFAULT_MODELS: dict[str, tuple[str, str]] = {
    "gemini": ("gemini-3.1-pro-preview", "gemini-3.1-flash-lite"),
    "anthropic": ("claude-opus-5-5", "claude-sonnet-5-5"),
    "openai": ("gpt-5.5", "gpt-6.1-terra"),
    "fake": ("fake-main", "fake-cheap"),
}

#: Further models the UI offers next to the defaults (D-056). The defaults stay the defaults, so experiments
#: keep their models unless a model is chosen deliberately; the manifest records the model of every call.
EXTRA_MODELS: dict[str, tuple[str, ...]] = {
    "gemini": (
        "gemini-4-carbon",
        "gemini-4-neon",
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
    ),
    "anthropic": ("claude-fable-5-2", "claude-haiku-5-5"),
    # gpt-5.5-2026-04-23: pinned main model of the evaluation (D-070)
    "openai": ("gpt-6.3-astra", "gpt-6.2-sol", "gpt-5.5-2026-04-23"),
    "fake": (),
}


class Caps(BaseSettings):
    """Configurable length caps (D-003), enforced at write time (D-013)."""

    model_config = SettingsConfigDict(env_prefix="MALC_CAP_", extra="ignore")

    summary: int = 200
    rationale: int = 600
    assumption: int = 200
    assumptions_count: int = 10
    question: int = 300
    glossary_def: int = 160
    intent_summary: int = 800
    comment: int = 1000
    resolution: int = 1000
    image_description: int = 8000


class Settings(BaseSettings):
    """Process-wide settings. Use :func:`get_settings` instead of instantiating directly."""

    model_config = SettingsConfigDict(env_prefix="MALC_", env_file=".env", extra="ignore")

    env: Literal["local", "gcp"] = "local"

    # --- storage (D-015: one JSON document per run + content-addressed blobs) -------------------
    storage_backend: Literal["memory", "local", "gcs"] = "local"
    local_data_dir: str = ".data"
    gcs_bucket: str | None = None
    gcs_prefix: str = "mal-copilot"

    # --- LLM provider (D-016) --------------------------------------------------------------------
    llm_provider: Provider = "gemini"
    model_main: str | None = None
    model_cheap: str | None = None
    temperature: float | None = None
    llm_timeout_s: int = 300
    llm_transport_attempts: int = 5
    llm_max_output_tokens: int = 32000
    #: Budget of the stage-1 language generation, repair and refinement calls (D-038): a language grows with
    #: its assets and attack steps, and thinking tokens count against the budget on Gemini.
    llm_max_output_tokens_language: int = 65536
    fake_fixtures_dir: str | None = None
    #: Fixtures of the demo case, offered as the replay set ``replay:demo`` in the UI (D-057); default:
    #: ``cases/demo/fixtures`` of the repository.
    demo_fixtures_dir: str | None = None
    record_fixtures_dir: str | None = None
    #: store every model call (system prompt, prompt, schema, answer) as a blob linked from the ledger (D-050)
    record_prompts: bool = True

    # Gemini: either Vertex AI (service account / ADC, recommended on GCP) or an API key.
    gemini_use_vertex: bool = True
    gemini_api_key: SecretStr | None = None
    vertex_project: str | None = None
    vertex_location: str = "global"

    # Anthropic: API key (Secret Manager on GCP) or Claude on Vertex AI.
    anthropic_api_key: SecretStr | None = None
    anthropic_use_vertex: bool = False
    anthropic_effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"
    anthropic_refusal_fallback: bool = True

    # OpenAI: API key (Secret Manager on GCP).
    openai_api_key: SecretStr | None = None

    # --- stage behaviour -------------------------------------------------------------------------
    max_retries: int = 3
    retry_strategy: Literal["patch", "full"] = "patch"
    #: Context sections given to downstream copilots (D-045). Only evaluation runs use another mode;
    #: the mode of a run is fixed when it is created and stored in its LCO.
    context_mode: Literal["full", "artifact_only", "no_decisions"] = "full"
    patch_failures_before_full: int = 2
    malc_path: str | None = None
    malc_timeout_s: int = 60
    rag_index_path: str | None = None
    rag_top_k: int = 3
    tokens_per_char: float = 0.25
    #: Stage 2: similarity (0..1) at which a near-verbatim inventory quote is accepted and replaced
    #: by the description's own text (D-035); 1.0 = only exact matches after normalisation.
    inventory_quote_min_similarity: float = 0.85
    #: Images (D-037): largest accepted upload, and the model that describes them (default: main).
    image_max_bytes: int = 10_000_000
    image_model: str | None = None

    # --- base languages (D-042) -------------------------------------------------------------------
    #: Limits for importing an existing MAL language from GitHub as the base of stage 1.
    base_language_max_files: int = 60
    base_language_max_bytes: int = 3_000_000
    base_language_timeout_s: int = 30
    #: Largest base-language summary (characters) put into the stage-1 prompt; a longer summary
    #: is cut and the cut is stated in the prompt.
    base_language_prompt_max_chars: int = 60_000
    #: Optional GitHub token (Secret Manager on GCP): higher API rate limit, private repositories.
    github_token: SecretStr | None = None

    # --- simulation bounds (stage 3) -------------------------------------------------------------
    sim_max_iterations: int = 20000
    sim_max_horizon: float = 10000.0

    # --- mal-toolbox analyses (WP4b) ----------------------------------------------------------------
    analysis_max_cut_size: int = 2  # largest blocking defense set that is searched
    analysis_max_path_hops: int = 8  # longest path (in edges) the path search enumerates
    analysis_max_paths: int = 20  # paths returned per query (shortest first)

    # --- evaluation (WP7) ---------------------------------------------------------------------------
    #: Folder with cases, experiments, baselines and prompts of the evaluation (default: ``<repo>/eval``).
    eval_dir: str | None = None
    #: Root of the project documentation shown in the UI (READMEs and ``docs/``, D-065); default: the
    #: repository.
    docs_dir: str | None = None
    #: Judge models per judge ID (``gemini`` / ``anthropic`` / ``openai``); default: the provider's main
    #: model.
    #: Default (D-071): the OpenAI judge is pinned to the snapshot of the main model, so a deployment needs no
    #: setting for it.
    eval_judge_models: dict[str, str] = Field(default_factory=lambda: dict(_EVAL_JUDGE_MODELS))
    #: Provider and model that the evaluation's factor level "main" stands for (D-071), independent of
    #: ``llm_provider``, which is the provider of ordinary runs. With ``llm_provider="fake"`` (offline) "main"
    #: stays the fake provider.
    eval_main_provider: str = "openai"
    eval_main_model: str = "gpt-5.5-2026-04-23"
    #: Model of the factor level "cheap" on the main provider (Q3, D-076), fixed here so that a change of
    #: ``DEFAULT_MODELS`` or ``MALC_MODEL_CHEAP`` never changes an experiment. OpenAI publishes no dated
    #: snapshot of GPT-6.1 Terra; the ID is its only snapshot and is recorded in the manifest.
    eval_cheap_model: str = "gpt-6.1-terra"
    #: Judges run at temperature 0 (NFR-2); ``None`` for models that reject a temperature.
    eval_judge_temperature: float | None = 0.0
    #: Per-judge override of ``eval_judge_temperature`` (D-067). OpenAI's GPT-5 reasoning models accept only
    #: their default temperature and answer 0 with HTTP 400, so the OpenAI judge sends none by default.
    eval_judge_temperatures: dict[str, float | None] = Field(default_factory=lambda: _NO_TEMPERATURE.copy())
    #: Parallel units per generator provider (FR-17); unlisted providers run one unit at a time.
    eval_concurrency: dict[str, int] = Field(default_factory=dict)
    #: Prices in currency units per million tokens: ``{"<model>": [input, output]}``. Needed for currency
    #: budgets and cost estimates; without a price the cost of that model is unknown (never guessed).
    eval_prices: dict[str, list[float]] = Field(default_factory=dict)
    #: ExPerT 3c/3d: ``combined`` (default, D-066: one call each over all matched evidence, as the ER 2025
    #: results were produced) or ``per_pair`` (one call each per matched pair, FR-22; about 2 x pairs calls).
    eval_expert_alignment: Literal["per_pair", "combined"] = "combined"
    #: API: run experiments in the request instead of a worker thread (tests; small offline experiments).
    eval_synchronous: bool = False
    #: An experiment run by another process counts as interrupted when its last heartbeat is older.
    eval_stale_after_s: int = 600
    #: Activity-log lines kept per experiment (oldest dropped).
    eval_log_max: int = 5000

    # --- API -------------------------------------------------------------------------------------
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])

    # --- web UI (UI spec, D-029/D-030) -------------------------------------------------------------
    #: Accept per-request LLM selection and API keys from the UI (headers ``X-LLM-*``). Keys are
    #: used for that request only and never stored or logged.
    client_llm_selection: bool = True
    #: Allow-list of selectable models per provider, e.g. ``{"gemini": ["gemini-3.1-pro-preview",
    #: "gemini-3.1-flash-lite"]}``. Providers not listed offer their two default models plus ``EXTRA_MODELS``.
    llm_allowed_models: dict[str, list[str]] = Field(default_factory=dict)
    #: Directory with the built web UI (``frontend/dist``); served at ``/`` when set.
    frontend_dist: str | None = None
    #: Access code for a publicly reachable deployment (D-033); unset = no check. Use a long random
    #: value from Secret Manager, e.g. ``openssl rand -base64 24``.
    access_token: SecretStr | None = None

    caps: Caps = Field(default_factory=Caps)

    @field_validator("gcs_bucket")
    @classmethod
    def _bucket_name(cls, value: str | None) -> str | None:
        """Accept ``gs://name/`` as well as ``name`` (the console shows both forms)."""
        if value is None:
            return None
        return value.strip().removeprefix("gs://").strip("/") or None

    def main_model(self) -> str:
        return self.model_main or DEFAULT_MODELS[self.llm_provider][0]

    def cheap_model(self) -> str:
        return self.model_cheap or DEFAULT_MODELS[self.llm_provider][1]

    def vision_model(self) -> str:
        """Model that turns uploaded images into text (D-037)."""
        return self.image_model or self.main_model()

    def evaluation_dir(self) -> Path:
        return Path(self.eval_dir) if self.eval_dir else Path(__file__).resolve().parents[2] / "eval"

    def documentation_dir(self) -> Path:
        return Path(self.docs_dir) if self.docs_dir else Path(__file__).resolve().parents[2]

    def allowed_models(self, provider: str) -> list[str]:
        """Models the UI may select for ``provider``: the configured allow-list, else defaults + extras."""
        configured = self.llm_allowed_models.get(provider)
        if configured:
            return list(configured)
        return list(dict.fromkeys([*DEFAULT_MODELS[provider], *EXTRA_MODELS.get(provider, ())]))


@lru_cache
def get_settings() -> Settings:
    """Return the cached process-wide settings.

    Library code receives a :class:`Settings` instance explicitly (dependency injection); only the
    entry points (CLI, API) call this function. Tests construct ``Settings(...)`` directly.
    """
    return Settings()
