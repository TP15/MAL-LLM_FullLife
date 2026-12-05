# WP3 — Stage-1 copilot: DSL definition (refactor & extend MAL-LLM)

> Depends on WP2 (LCO, protocol, LLM layer). Decisions: D-001, D-005, D-008, D-009.

## Goal
Turn the legacy `/generate-mal` endpoint into stage 1 of the pipeline: same capability (CTI / domain text →
compilable `.mal`), but every session now writes artifacts, validation results, design decisions, open questions
and a glossary into the LCO, supports iterative refinement, and ends at a human gate.

## What the legacy code does today (`deployment_folder/main.py`)
Read it fully before starting. Known facts:
- One synchronous endpoint `POST /generate-mal` (form fields `prompt`, `api_key`, optional `files`).
- Reads PDF/DOCX/text uploads into the prompt; retrieves 3 RAG chunks (FAISS at `/app/faiss_index`,
  `all-mpnet-base-v2`); calls Gemini (`gemini-3-pro-preview`, hard-coded) with `response_schema` derived from
  the Pydantic `MALModel`; validates with Pydantic; transpiles with `json_to_mal`; runs `malc` **once**.
- **There is no compile-retry loop.** A compile error is returned to the caller as text.
- `malc` input is written to a fixed file `temp_generated.mal` in the working directory → race condition under
  concurrent requests.
- CORS allows the existing frontend origin; the response contract is
  `{status, mal_code, compiler_status, parsed_json}`. The frontend depends on it.

## Out of scope
Async execution and LangGraph (WP6). New frontend views (WP6). Changing the generation prompt's substance.

## Target layout
```
src/mal_copilot/stages/common/retry.py         # validator-driven retry loop (patch | full), reused by WP4/WP5
src/mal_copilot/stages/stage1_dsl/
  mal_schema.py      # MALModel & friends, moved verbatim from legacy
  transpile.py       # json_to_mal, moved verbatim
  prompts.py         # INITIAL_PROMPT_TEMPLATE (verbatim) + new prompts (rationale, glossary, refine, patch)
  rag.py             # RAG retrieval, index path from settings
  ingest.py          # file → text (pdf/docx/txt)
  elements.py        # MALModel → set of qualified element names; element diff between two models
  service.py         # Stage1Service
src/mal_copilot/validators/malc.py
src/mal_copilot/api/stage1.py                   # FastAPI router
```

## Milestones
- [x] **M1 Characterisation & move.** Create `cases/demo/` (small CTI text, e.g. phishing → credential theft →
  lateral movement → database exfiltration) and 3–5 `MALModel` JSON fixtures (include inheritance, defenses, all
  TTC types). Record legacy `json_to_mal` output for each fixture as golden files. Move schema, transpiler, RAG,
  ingest and prompt into the package **without behaviour change**. *Verify:* golden tests pass against the new
  modules.
- [x] **M2 Legacy adapter.** `deployment_folder/main.py` becomes a thin adapter over the package with the
  identical request/response contract. Keep `api_key` working but log a deprecation warning; when absent, use
  server-side credentials (D-005). *Verify:* contract test with FastAPI `TestClient` + `FakeLLMClient`
  comparing response keys and `mal_code` to the golden output.
- [x] **M3 `MalcValidator`.** Run malc in a `tempfile.TemporaryDirectory`, with timeout, capture
  `malc --version` (or equivalent) as `validator_version`. Parse stderr into `Diagnostic`s (line, message,
  stable code); inspect the real malc error format first and keep sample outputs as fixtures. Also wrap
  Pydantic `ValidationError` as diagnostics (`SCHEMA_*` codes) so the retry loop sees one format.
  *Tests:* unit tests on recorded stderr samples; `integration` test against the real binary with one valid and
  one invalid file.
- [x] **M4 Retry loop (`stages/common/retry.py`).** Generic over artifact type: `generate → validate →
  (fail) → repair → validate …` up to `MALC_MAX_RETRIES` (default 3). Strategy per D-008:
  `patch` = copilot returns JSON-Patch ops (`value` as a JSON-encoded string for Gemini schema compatibility)
  against the last attempt, applied with a deterministic patch library; input contains the last attempt once,
  its sha256, the diagnostics, and the patches so far. After 2 failed patch applications → `full`.
  Every attempt is stored as an artifact version (`supersedes` chain) with its `ValidationResult`; ledger
  `purpose=retry`, `attempt=n`. *Tests:* scripted `FakeLLMClient` covering success on attempt 1, success after a
  patch, patch-apply failure → full fallback, exhaustion → stage stays `in_progress` with diagnostics.
- [x] **M5 Stage1Service + LCO integration.**
  - `generate(run_id, prompt, files)` — creates the run if needed (`user_intent` = prompt verbatim + file names),
    `start_stage(dsl)`, generation call (prompt identical to legacy), retry loop, store `mal_json` + `mal_source`.
  - Rationale extraction (D-009): second call with the cheap model → `DesignDecision`s (summary, rationale,
    assumptions) and `OpenQuestion`s (e.g. "TTC values are placeholders, revisit in simulation").
    `affected_elements` come from `elements.py`, not from the LLM. For the initial generation, link each
    decision to the elements it names; reject names that do not exist in the model.
  - `refine(run_id, instruction)` — copilot returns `{patch, decisions[]}`; apply, validate, retry if needed;
    `affected_elements` = element diff old→new; origin `copilot_proposed`.
  - `submit_human_edit(run_id, mal_json, rationale?)` — human-directed change; diff → decision with origin
    `human_directed`; if no rationale is given, the cheap model drafts one and `rationale_drafted_by_llm=True`.
  *Tests:* decisions get correct `affected_elements` from diffs; invented element names are rejected; every
  change produces a new artifact version.
- [x] **M6 Glossary.** Element set from `elements.py`; one cheap structured call for definitions; validator:
  returned keys must equal the element set exactly (missing/extra → retry once, then fail). *Tests:* offline
  with fixtures.
- [x] **M7 Gate & handoff package (D3.3).** `approve` / `override` wired to the WP2 protocol (digest generated on
  approve). CLI `export-handoff --run <id> --stage dsl --out <dir>` writes `.mal`, `mal.json`, `digest.json`,
  `decisions.json`, `open_questions.json`, `glossary.json`. *Verify:* offline run on `cases/demo` with
  `--llm fake` produces the package; commit the expected package as a fixture for WP4.
- [x] **M8 API.** Router `/v1/runs` (create), `/v1/runs/{id}/dsl/generate`, `/refine`, `/edit`,
  `/v1/runs/{id}/gates/dsl/approve|override`, `GET /v1/runs/{id}` (LCO view without blob contents).
  Synchronous for now; handlers stay thin so WP6 can move them behind a queue. *Tests:* TestClient happy path.
- [ ] **M9 Regression vs. original MAL-LLM (D3.2).** Needs owner input: the five MITRE TTP inputs from the ER2025
  evaluation and their original outputs in `eval/regression/`. Script runs each input N=3 times through stage 1
  (real Gemini, `integration`) and reports: compile success on attempt 1, success after retries, element counts,
  structural diff to the original output, tokens and latency per run. Output `eval/regression/report.md`.
  The refactor must not reduce first-attempt compile success. If inputs are missing, stop and ask.
- [x] **M10 Existing language as base (D-042).** A run may name an existing MAL language by its GitHub link
  (e.g. `mal-lang/coreLang`, `mal-lang/CadsLang`). The import is deterministic (entry file, includes, flatten,
  compile; pinned by commit and sha256 in `UserIntent.base_language`); the copilot generates only an extension
  (`extends`, `+>`, new associations); the stored `.mal` is self-contained (extension + base). API field
  `base_language_url`, `POST /v1/base-languages/preview`, CLI `--base-language`, UI field "Base language".

## Definition of done
M1–M8 ticked; M9 report exists or is blocked only on missing inputs (say so in the PR); legacy frontend contract
unchanged; offline `e2e --case cases/demo --llm fake` reaches an approved stage 1 with a digest.

## Stop and ask the owner if
- Behaviour of the legacy prompt or schema would need to change to make something work.
- The malc error format cannot be parsed reliably.
- The frontend contract cannot be kept.

---

## Implementation status (October 2026)

| Milestone | Status | Where |
|---|---|---|
| M1 | adapted (D-018): demo case + language fixture; golden `.mal` of the re-implemented transpiler. The legacy code (added later in `MAL-LLM Backend/`) was reviewed: three representation bugs, therefore not moved verbatim (`docs/notes/legacy_comparison.md`) | `cases/demo/`, `stages/stage1_dsl/` |
| M2 | adapted (D-018): legacy contract `POST /generate-mal` provided by the new API with the original semantics; `api_key` still used per request + deprecation warning | `api/app.py`, `test_legacy_*` |
| M3 | done with mal-toolbox compiler + tree-sitter syntax check + reference `malc` 0.2.0 (bundled); recorded malc outputs as fixtures; agreement test; MAL lint (D-017, D-024) | `validators/malc.py`, `docs/notes/mal_validator.md` |
| M4 | done – patch/full, fallback after 2 failed patches, every attempt versioned | `stages/common/retry.py`, `tests/unit/test_stage1.py` |
| M5 | done – generate, refine, human edit; decisions with code-computed elements | `stages/stage1_dsl/service.py` |
| M6 | done (D-019: descriptions first, LLM only for missing definitions) | `stages/common/glossary.py` |
| M7 | done – `mal-copilot export-handoff --stage dsl`; demo fixtures serve as WP4 input | `cli.py`, `cases/demo/` |
| M8 | done – `/v1/runs/...` endpoints | `api/app.py` |
| M10 | done (D-042) – import, extension prompt, base-aware validation, glossary, Tier 0, export; offline tests with a two-file fixture, live test against coreLang and CadsLang | `stages/stage1_dsl/base_language.py`, `tests/unit/test_base_language.py`, `tests/integration/test_base_language_live.py` |
| M9 | superseded by WP7: the ER 2025 inputs and outputs are the cases `eval/cases/R`, `T1`–`T5`; `eval/run_stage1_eval.py` is replaced by `mal-copilot eval run Q1|Q2|Q3` | `eval/` |
