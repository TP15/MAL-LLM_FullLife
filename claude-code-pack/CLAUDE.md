# MAL Copilot — LLM copilots across the MAL lifecycle

Research prototype for a journal paper. Extends MAL-LLM (text → compilable `.mal`) to the full lifecycle:
**Stage 1** DSL (`.mal`) → **Stage 2** instance model → **Stage 3** simulation config + analyst report.
Core contribution: the **Lifecycle Context Object (LCO)** and the **Validated Handoff Protocol**.
Work-package specs live in `docs/plan/`. Read the spec of the WP you work on before touching code.

## Non-negotiable design rules
- Autonomous within a stage, human-gated between stages. A stage never starts the next stage itself.
- IMPORTANT: Never trust the LLM's own claim of correctness. An artifact may cross a gate only with a passing
  `ValidationResult` from an independent, deterministic validator (malc / conformance checker / sim-config validator)
  AND a recorded human approval.
- Downstream copilots may only reference elements that exist in upstream artifacts. If nothing fits: flag it
  (gap report / diagnostic), never invent.
- A gate override sets the named `DesignDecision`s to `invalidated` (no cascade). Invalidated decisions never
  appear in assembled context.
- Artifact content lives in blob storage; the LCO stores references + sha256 only.
- Numbers in reports come from deterministic code, never from LLM prose.

## Terminology (use verbatim in code, docs, commits)
copilot (never "agent") · stage · gate · Lifecycle Context Object (LCO) · Validated Handoff Protocol ·
StageArtifact · StageDigest · DesignDecision · ValidationResult · Tier 0 / Tier 1 / Tier 2 context

## Repo layout
- `deployment_folder/main.py` — legacy MAL-LLM endpoint `/generate-mal`. Keep it working until WP3 turns it
  into a thin adapter. Do not delete.
- `src/mal_copilot/` — new package: `config.py`, `lco/`, `llm/`, `storage/`, `validators/`,
  `stages/{common,stage1_dsl,stage2_instance,stage3_sim}/`, `api/`, `cli.py`
- `tests/` — unit tests by default; tests needing malc, Gemini, Postgres or GCS are marked `integration`
- `cases/` — case-study inputs, fake-LLM fixtures, expected outputs
- `docs/plan/` — WP specs, `DECISIONS.md` (ADR log), `GCP_SETUP.md`

## Commands
- Install: `uv sync --all-extras`
- Unit tests: `uv run pytest -m "not integration"` (run single files while iterating)
- Integration tests: `uv run pytest -m integration`
- Lint/format: `uv run ruff check --fix . && uv run ruff format .`
- Types: `uv run mypy src`
- Offline end-to-end demo: `uv run python -m mal_copilot.cli e2e --case cases/demo --llm fake`

## Conventions
- Python 3.11+, Pydantic v2, full type hints, mypy clean.
- Every LLM call goes through `mal_copilot.llm.LLMClient`. Unit tests use `FakeLLMClient` with recorded
  fixtures — no network in unit tests.
- Model names, token budgets, retry limits and `max_length` caps are config (`mal_copilot.config.Settings`,
  env vars), never hard-coded.
- Secrets never in code or request bodies. Locally `.env` (gitignored); on GCP service account + Secret Manager.
- One commit per milestone, prefix `wpN-mK:`. Tick the milestone checkbox in the spec in the same commit.
- A design choice not covered by `docs/plan/DECISIONS.md` → add an ADR entry in the same commit, or stop and ask
  if it changes the paper's claims.

## Gotchas
- `malc` is a binary at `$MALC_PATH` (Docker: `/app/malc`). Tests needing it are `integration` and skip if absent.
- mal-toolbox and mal-simulator APIs changed a lot between versions. Pin versions and inspect the installed API
  before coding against it; write findings to `docs/notes/`.
- Gemini structured output rejects some JSON-Schema features. Reuse the legacy flattening helpers
  (`get_inlined_schema`, `remove_key_recursive`, `simplify_optional_anyof`).
- When compacting, preserve: current WP + milestone, modified files, failing tests, open questions for the user.
