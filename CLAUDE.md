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
- `src/mal_copilot/` — package: `config.py`, `lco/`, `llm/` (Gemini, Claude, OpenAI, fake), `storage/`,
  `validators/`, `analysis/` (mal-toolbox attack-graph analyses, WP4b),
  `stages/{common,stage1_dsl,stage2_instance,stage3_sim}/`, `api/app.py`, `cli.py`, `pipeline.py`
- `MAL-LLM Backend/` and `MAL-LLM Frontend/` — the original MAL-LLM system (reference only, do not modify).
  Its HTTP contract `/generate-mal` is served by `api/app.py` and must keep working; its `malc` binary and
  CAPEC `faiss_index` are reused (D-017, D-018). Differences: `docs/notes/legacy_comparison.md`.
- `tests/` — unit tests by default; tests needing malc, real LLMs or GCS are in `tests/integration/` (marked)
- `cases/` — case-study inputs, fake-LLM fixtures, expected outputs (`cases/demo/expected/` is a regression oracle)
- `eval/` — evaluation scripts for the paper
- `docs/` — architecture, protocol spec, providers, deployment, evaluation, `notes/`;
  `docs/plan/` — WP specs (with implementation status), `DECISIONS.md` (ADR log)

## Commands
- Install: `uv sync --all-extras`
- Unit tests: `uv run pytest -m "not integration"` (run single files while iterating)
- Integration tests: `uv run pytest -m integration`
- Lint/format: `uv run ruff check --fix . && uv run ruff format .`
- Types: `uv run mypy src`
- Offline end-to-end demo: `uv run mal-copilot e2e --case cases/demo --llm fake`
- API locally: `uv run uvicorn mal_copilot.api.app:app --reload`

## Conventions
- Python 3.11+, Pydantic v2, full type hints, mypy clean.
- Every LLM call goes through `mal_copilot.llm.base.LLMClient` (provider chosen by `MALC_LLM_PROVIDER`). Unit tests use `FakeLLMClient` with recorded
  fixtures — no network in unit tests.
- Model names, token budgets, retry limits and `max_length` caps are config (`mal_copilot.config.Settings`,
  env vars), never hard-coded.
- Secrets never in code or request bodies. Locally `.env` (gitignored); on GCP service account + Secret Manager.
- Storage is one JSON document per run + content-addressed blobs (D-015); no database.
- One commit per milestone, prefix `wpN-mK:`. Tick the milestone checkbox in the spec in the same commit.
- A design choice not covered by `docs/plan/DECISIONS.md` → add an ADR entry in the same commit, or stop and ask
  if it changes the paper's claims.

## Gotchas
- The stage-1 validator uses the mal-toolbox compiler plus, if `MALC_MALC_PATH` is set, the reference `malc`
  (bundled at `MAL-LLM Backend/deployment_folder/malc`, not executable in git — copy + chmod). mal-toolbox
  silently recovers from syntax errors — keep the tree-sitter check first. In MAL an enabled defense only
  blocks AND steps: guarded steps must be `&` steps (lint `MAL_DEFENSE_GUARDS_OR_STEP`).
- Import mal-toolbox only via `validators/maltoolbox_env.maltoolbox_modules()` (avoids a `logs/` dir in cwd).
- Import mal-simulator only via `validators/maltoolbox_env.malsim_rules()` (its package opens `logs/malsim_log.txt`
  relative to cwd). The stage-3 engine takes blocking and necessity from it (D-059); keep own MAL rules out.
- Changing fixtures or deterministic code changes `cases/demo/expected/`; regenerate with the e2e command and review the diff.
- mal-toolbox and mal-simulator APIs changed a lot between versions. Pin versions and inspect the installed API
  before coding against it; write findings to `docs/notes/`.
- Provider structured-output features accept different JSON-Schema subsets. Always go through
  `llm/schema_utils.portable_schema` (helpers `get_inlined_schema`, `remove_key_recursive`, `simplify_optional_anyof`).
- When compacting, preserve: current WP + milestone, modified files, failing tests, open questions for the user.
