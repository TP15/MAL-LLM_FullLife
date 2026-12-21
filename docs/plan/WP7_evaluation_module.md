# WP7 — Evaluation module: built-in quantitative evaluation (E1–E4)

> Depends on WP2–WP5 and the UI (UI_spec.md). Source of the experiment design: the doc
> "E1–E4 – Quantitative Evaluation" (Claude project, 5 Dec 2026) and `paper/evaluation_design.md`.
> Decisions to record: D-043 (LLM judges), D-044 (historical MAL-LLM prompt baseline), D-045 (context mode).

## 1. Goal
The tool gets its own **Evaluation** section. It runs the quantitative experiments of the paper (Q1–Q10) from
the UI or the CLI, scores the results with deterministic code and with three LLM judges, and produces the
tables of the paper. Every number in a result table comes from code that reads stored runs; no number is
written by a model.

Principle: an evaluation is a **batch of ordinary runs** plus **scoring jobs**. Runs use the same copilots,
validators and LCO as a normal run; only the configuration (provider, context mode, repair budget, retrieval)
and the automatic gate approval differ. The evaluation never changes the behaviour of a normal run.

## 2. Out of scope
- Human studies (E5) and their instrumentation (UI_spec §12 stays separate).
- Human scoring of any quantitative result. All scoring is automatic (compiler, deterministic code,
  LLM judges). Agreement between judges is the quality signal.
- New simulation semantics (D-010 stays as decided).
- The human participants of ER 2025 (D-046): neither re-run nor compared. The comparison is between the historical
  MAL-LLM process and the new copilots; the reference cases (CTI cases, enterpriseLang references) are the gold standard.

## 3. Terms
| Term | Meaning |
|---|---|
| Case | Input set of one experiment unit: R (scenario with 20 requirements), T1–T5 (MITRE techniques), L1–L3 (lifecycle) |
| Condition | One combination of factors: generator provider, context mode, repair budget, repair strategy, retrieval, baseline flag |
| Experiment | Cases × conditions × repetitions, with a fixed scoring plan (Q1–Q10) |
| Evaluation run | One ordinary run (LCO) created by an experiment, tagged with case, condition and repetition |
| Judge | An LLM provider used only for scoring (Claude, Gemini, ChatGPT), never as a copilot in the same role |
| Scoring job | Applies one scorer to one artefact with one judge (or none, for deterministic scorers) |
| Reference data | Fixed historical values and artefacts from ER 2025 (tables 1 and 2, outputs, catalogue) |

## 4. Functional requirements

### 4.1 Case registry
- **FR-1** Cases are stored as folders under `eval/cases/<case_id>/` with a `case.yaml` (id, title, kind,
  inputs, references, scorers) and the input files. Kinds: `stage1_requirements` (R), `stage1_reference`
  (T1–T5), `lifecycle` (L1–L3).
- **FR-2** Case R contains: the incident report IR-2025-0427 (the text given to MAL-LLM in ER 2025), the
  20-requirement catalogue (id, section, item, description, notes, strict-name flag), and the reference artefacts
  of ER 2025 (MAL-LLM output with its JSON model, Base-LLM output). No participant outputs (D-046).
- **FR-3** Cases T1–T5 contain: the input text of the MITRE page, the enterpriseLang reference `.mal`, the
  MAL-LLM output of ER 2025, and both the ID used in the ER paper and the actual ATT&CK ID
  (T0817/T1189, T0819/T1190, T0862/T0862, T0865/T1566.001, T0866/T1133).
- **FR-4** Lifecycle cases L1–L3 contain: threat intelligence, system description, analysis question with
  variants, reference language, reference instance model, reference simulation config, expert component list,
  6–10 probes (FR-20), and 3–5 seeded unrepresentable components.
- **FR-5** Reference data of ER 2025 (table 1: syntax errors, semantic errors, time per method; table 2:
  precision, recall, F1, content, style per technique; matched / reference-only / generated-only counts) is
  stored in `eval/cases/er2025_reference.json` and shown next to new results. It is read-only.
- **FR-6** The UI lists all cases with kind, inputs, references and which experiments use them. Cases can be
  previewed but not edited in the UI (changes go through the repository).

### 4.2 Conditions
- **FR-7** Generator provider per condition: `gemini`, `anthropic`, `openai` (model IDs from `Settings`, stored
  with every run as returned by the provider).
- **FR-8** Context mode (`MALC_CONTEXT_MODE`, D-045): `full` (current behaviour), `artifact_only` (Tier 0 + task),
  `no_decisions` (Tier 0 + intent, digest, questions, answers, glossary + task). The assembler selects
  sections; the mode is stored in the LCO and in the ledger export. Default `full`; a normal run never
  changes mode.
- **FR-9** Repair budget (0, 1, 3) and strategy (`patch`, `full`) for stage 1 per condition, overriding
  `max_retries` / `retry_strategy` for evaluation runs only.
- **FR-10** Retrieval on / off per condition (`rag_index_path` set or unset).
- **FR-11** **Historical MAL-LLM baseline** (D-044): one LLM call with the system prompt and JSON schema of the
  legacy notebook (`MAL_LLM.ipynb`), no retrieval, no compiler loop, no LCO context. Implemented as a separate
  baseline runner, not as a copilot. Gemini receives the schema via `response_schema`; Claude and OpenAI via
  their structured output through `llm/schema_utils.portable_schema` (OpenAI in strict mode, D-067). The prompt text is copied verbatim into
  `eval/baselines/mal_llm_2025/` with the source commit noted.
- **FR-12** Gate approval in evaluation runs is automatic when the validator passes and is recorded as
  `approved_by: "eval-auto"`. A stage that does not pass within its repair budget ends the run with outcome
  `failed_validation`; this is a result, not an error.

### 4.3 Experiments
- **FR-13** Experiments are defined as YAML in `eval/experiments/<id>.yaml`: cases, factor levels, repetitions
  (default 5), scorers, judges, and which stage is fixed (e.g. Q6 fixes stage 1 per case). The predefined set:

| ID | Cases | Conditions | Repetitions | Scorers |
|---|---|---|---|---|
| Q1 | R | 3 providers × {new stage 1, historical baseline}; retrieval off; sequential (D-069) | 5 | compiler (first-attempt rate), requirements (3 judges), time, size |
| Q2 | T1–T5 | main model × {new stage 1, historical baseline}; retrieval off (D-069) | 5 | compiler, ExPerT (3 judges), Jaccard vs ER 2025 output; table B as a/b/c decomposition with Q2b |
| Q2b | ER 2025 outputs of R and T | no generation | – | requirements and ExPerT (3 judges) |
| Q3 | T1–T5 (D-068) | main provider, cheap model × repair {0, 3 patch, 3 full} | 5 | compiler, attempts, tokens, latency |
| Q4 | R, T1–T5 | main provider × retrieval {on, off} | 5 | as Q1 / Q2 |
| Q6 | L1–L3 | context mode {full, artifact_only, no_decisions}; stage 1 fixed | 5 | probes, validity |
| Q6b | L1 | second model family × context mode {full, artifact_only}; stage 1 fixed (D-069) | 5 | probes, validity |
| Q7 | L1–L3 | full; override one probe decision, regenerate stages 2–3 | 5 | probes, context membership, report citations |
| Q8 | all runs of Q6, Q9 | – | – | tokens per tier vs. number of records |
| Q9 | L1–L3 | context mode {full, artifact_only}; all stages generated | 5 | stage pass rates, reference agreement, probes, tokens, latency, metric deviation |
| Q10 | all recorded runs | replay offline; 20 seeds per reference model | – | byte equality, seed spread, run-to-run variation |

- **FR-14** Before an experiment starts, the tool shows a **dry run**: number of runs, number of LLM calls
  (estimated per scorer, ExPerT counted per matched pair), estimated tokens and cost per provider from the
  ledger of a pilot run. The user must confirm; a per-experiment budget cap (tokens or currency) stops the
  experiment when reached and marks remaining units `not_run_budget`.
- **FR-15** An experiment can run a **pilot** (one case, one repetition, all judges) before the full batch.
- **FR-16** Every experiment writes a **manifest**: commit hash, model IDs per role (generator, judge),
  temperatures, retrieval setting, repair settings, all caps, prompt hashes, start and end time. Since D-067
  the temperatures name "provider default" where none is sent, per judge as `judge:<id>`, and `retrieval`
  says whether retrieval is in force ("on: <index>" / "off: <reason>"); the image gets the commit as build
  argument `GIT_COMMIT`, and an experiment created without a commit logs a warning.
- **FR-17** Units run in a queue with a configurable concurrency per provider. A unit is idempotent: re-running
  an experiment skips units that already have a stored result for the same manifest.
- **FR-18** All model answers of evaluation runs are recorded (`RecordingLLMClient`) so that every unit can be
  replayed offline (Q10 a).

### 4.4 Scorers
All scorers are pure functions over stored artefacts plus, where named, judge calls. Each scorer writes one
`ScoreRecord` (FR-27).

- **FR-19 Compiler scorer.** Syntax errors = diagnostics of the stage-1 validator (tree-sitter check,
  mal-toolbox, reference `malc` if configured) on the final language; also first-attempt compile success,
  attempts, size (lines, assets, attack steps, defenses, associations).
- **FR-20 Probe scorer.** A probe = (upstream record id, downstream artefact kind, predicate id, params).
  Predicates are deterministic Python functions in `eval/probes/`. The scorer reports holds / does not hold /
  not applicable. Probe definitions are frozen per case before the full batch (pilot may revise them).
- **FR-21 Requirements scorer (case R).** Each of the 20 requirements is judged present (0/1) with a code
  quote as evidence by each of the three judges. Two counts: `strict` (names as in the catalogue, the ER 2025
  rule, e.g. REQ-15 requires "AuthData") and `lenient` (semantically equivalent names accepted). Semantic
  errors = 20 − majority-present count. The evidence quote must occur in the artefact; a quote that does not
  occur makes that judge's answer invalid for the requirement (counted, not repaired).
- **FR-22 ExPerT scorer (cases T).** Runs prompts 3a (aspect extraction for reference and generated language),
  3b (matching), 3c (content alignment per matched pair), 3d (style alignment per matched pair), copied
  verbatim from the legacy repository (`EVAL_MAL/QUALEval/promptfor3*.txt`). Precision = matched /
  (matched + generated-only), recall = matched / (matched + reference-only), F1 harmonic mean; content and
  style mapped to LOW / MEDIUM / HIGH as in ER 2025. The metric formulas are code, not prompt output.
  Since D-066, 3c and 3d run once over all matched evidence by default, as ER 2025 did; per matched pair is
  `per_pair` (UI: *Server settings → Evaluation → ExPerT alignment*, D-074; or `MALC_EVAL_EXPERT_ALIGNMENT`).
- **FR-23 Judge matrix.** Each judged scorer runs with all three judges. Results are stored per
  (generator, judge). The headline value is the mean of the two judges of other families; the self-judged
  value is stored and shown separately; their difference is reported as homologous bias.
- **FR-24 Judge agreement.** Krippendorff's alpha over the three judges per decision type (requirement
  present, aspect matched, content level, style level). Decisions without majority are flagged `uncertain`
  and counted separately.
- **FR-25 Reference agreement scorer (L cases).** Type agreement per inventory component, precision / recall
  of links and defence states vs. the reference instance model; set agreement of entry points, targets and
  variant defence states vs. the reference config; deviation of P(success) from the reference run with the
  same seed, iterations and horizon.
- **FR-26 Cost and time scorer.** From the token ledger: input / output tokens per stage and purpose, calls,
  latency; for R also time to first compilable language.

### 4.5 Storage
- **FR-27** One JSON document per experiment (`eval_experiments/<id>.json`: manifest, unit list, status) and
  one per scoring record; artefacts and raw judge answers as content-addressed blobs (D-015). Evaluation runs
  are ordinary LCO runs with a tag `{experiment_id, case_id, condition_id, repetition}`.
- **FR-28** Export of an experiment as a zip: manifest, all LCO exports, recorded answers, score records, CSV
  per scorer. The zip is the archive for the paper. Since D-067 it also holds the paper tables the experiment
  contributes to (`tables/A|B|C.csv|md|tex`, with the ER 2025 rows), `er2025_reference.json` and
  `judge_status.json` (valid and failed records per judge).

### 4.6 Results and tables
- **FR-29** Aggregation is deterministic code: per case and condition median and range over repetitions;
  paired differences between context modes per case; no significance tests.
- **FR-30** The tool renders the paper tables with ER 2025 reference rows: table A (case R: syntax errors,
  semantic errors strict and lenient, time, size; rows for Base-LLM and MAL-LLM from FR-5 (D-046), then new
  stage 1 and historical baseline per provider), table B (T1–T5: F1 ER 2025, F1 new per provider with judge
  range, content, style), table C (L cases: probes held per mode, pass rates, reference agreement, input
  tokens). Export as CSV, Markdown and LaTeX (booktabs).
- **FR-31** Charts: probe adherence per mode and case (median with range), F1 per technique (ER 2025 vs new),
  judge matrix heatmap. Charts read the same aggregated data as the tables.

### 4.7 UI: Evaluation section
- **FR-32** New top-level route `/eval` reachable from the header (next to the run selector). It does not appear
  inside the stage stepper of a run.
- **FR-33** List and detail (D-075). `/eval` lists the experiments (status, progress, cases, conditions,
  judges; filter by status and text) with **New experiment**; a switch shows the **Reference cases** (FR-6)
  instead. `/eval/new` creates an experiment from template Q1–Q10 and opens it. `/eval/<id>` is one
  experiment: header with status, progress and the action that fits the status (pause, resume, cancel with
  confirmation) and the **Export** menu (FR-28); tabs **Run** (dry run FR-14 and start, units by status,
  current cost vs. budget, failures with reason, activity log, setup and manifest) · **Results** (tables FR-30,
  charts FR-31) · **Judges** (agreement FR-24, uncertain decisions with the three answers side by side, self
  vs. other). A finished experiment opens on Results. Old addresses `/eval?exp=…&tab=…` redirect.
- **FR-34** Every result cell links to its unit: the evaluation run opens in the normal workspace (read-only
  banner "evaluation run") so that artefacts, decisions and context can be inspected.
- **FR-35** API keys for judges use the same mechanism as generators (UI_spec §10): per-request headers, one
  entry per provider; the UI shows which providers are configured before an experiment can start.

### 4.8 API and CLI
- **FR-36** Endpoints under `/v1/eval`: `GET /cases`, `GET /cases/{id}`, `GET /experiments`,
  `POST /experiments` (from template + overrides), `POST /experiments/{id}/dry-run`,
  `POST /experiments/{id}/start|pause|cancel`, `DELETE /experiments/{id}` (D-077), `GET /experiments/{id}/status`,
  `GET /experiments/{id}/results?table=A|B|C&format=json|csv|md|tex`, `GET /experiments/{id}/judges`,
  `GET /experiments/{id}/export`. Errors as `{code, message, details}`.
- **FR-37** CLI: `mal-copilot eval list`, `eval dry-run <exp>`, `eval run <exp> [--pilot] [--budget …]`,
  `eval score <exp> [--judges …]`, `eval table <exp> --table A --format tex`, `eval export <exp>`,
  `eval delete <exp> [--yes]` (D-077).
  `eval/run_stage1_eval.py` is replaced by `eval run Q3`.

## 5. Non-functional requirements
- **NFR-1 Isolation.** Evaluation code lives in `src/mal_copilot/evaluation/`; stage services gain only the
  context-mode switch (FR-8) and overrides passed via settings. No evaluation logic inside copilots.
- **NFR-2 Determinism.** Same stored runs → identical score records and tables (byte-identical CSV). Judges run
  at temperature 0; their raw answers are stored so scores can be recomputed without new calls.
- **NFR-3 Every LLM call** (generator, baseline, judge) goes through `LLMClient` and the ledger; purposes
  `eval_generate`, `eval_baseline`, `eval_judge_<scorer>`.
- **NFR-4 Cost control.** Dry run before every start, budget cap enforced, pilot available (FR-14, FR-15).
- **NFR-5 Reproducibility.** Manifest per experiment; replay of any unit offline; commit hash in every table
  footer.
- **NFR-6 Privacy.** No data of the ER 2025 participants is stored or shown (D-046): no outputs, scores, times
  or task sheets.
- **NFR-7 Tests.** Unit tests without network: scorers on fixtures, metric formulas against the ER 2025 counts
  (e.g. T1: 60 matched, 4 reference-only, 43 generated-only → P 0.58, R 0.94, F1 0.72), aggregation golden
  files, a full experiment with the fake provider and fake judges.
- **NFR-8 Language.** Code and UI in English; terminology as in CLAUDE.md (copilot, stage, gate, LCO …).

## 6. Target layout
```
src/mal_copilot/evaluation/
  cases.py          # case registry, case.yaml schema
  conditions.py     # condition model, settings overrides, context mode
  experiments.py    # experiment model, queue, idempotency, budget
  baseline.py       # historical MAL-LLM prompt baseline (D-044)
  scorers/          # compiler.py, probes.py, requirements.py, expert.py, reference.py, cost.py
  judges.py         # judge matrix, agreement (Krippendorff's alpha)
  aggregate.py      # medians, ranges, paired differences
  tables.py         # tables A–C, csv / md / tex
  service.py        # EvaluationService used by API and CLI
eval/cases/{R,T1..T5,L1..L3}/ · eval/cases/er2025_reference.json
eval/experiments/Q1.yaml … Q10.yaml · eval/probes/ · eval/baselines/mal_llm_2025/ · eval/prompts/expert/
frontend/src/routes/eval/…
```

## 7. Milestones
- [x] **M1 Reference data and cases R, T1–T5.** Import from TP15/MAL-LLM `EVAL_MAL` (catalogue, outputs,
  inputs, ExPerT results), write `er2025_reference.json`. *Check:* recomputed precision / recall /
  F1 from the stored ExPerT counts equal table 2 of ER 2025 (to two decimals).
  *Status:* done with `eval/tools/import_er2025.py` and the ER 2025 paper (tables 1 and 2 entered). Only the
  LLM rows of table 1 (D-046). T1 and T2 match table 2 exactly; T3–T5 differ by 0.01 from the stored ExPerT counts
  (owner informed; the published values are the reference rows, the recomputed values are shown next to them).
- [x] **M2 Context mode (I-1) and settings overrides.** *Check:* assembler tests per mode; normal runs unchanged
  (demo regression byte-identical).
- [x] **M3 Experiment engine.** YAML, queue, idempotency, manifest, auto-approval, recording, dry run, budget.
  *Check:* fake-provider experiment over R with 2 conditions × 2 repetitions.
  *Status:* done (`evaluation/experiments.py`, `scoring.py`, `store.py`; `tests/unit/test_eval_experiment.py`:
  Q1 with provider `fake`, pipeline copilot/baseline, 2 repetitions; idempotent re-run, pilot, dry run, budget).
- [x] **M4 Historical baseline (D-044).** *Check:* offline fixture reproduces the ER 2025 MAL-LLM output format.
  *Status:* done. Prompt and schema verbatim from the ER 2025 notebook; notebook transpiler with the backend's
  association line reproduces the stored ER 2025 output byte for byte. That output fails the mal-toolbox check
  (inverted association roles). Real-provider check of the non-ASCII schema keys is part of M10.
- [x] **M5 Scorers: compiler, cost, requirements, ExPerT, judge matrix, agreement.** *Check:* unit tests of
  NFR-7; strict vs. lenient on REQ-15.
  *Status:* done (`evaluation/scorers/`, judge matrix and agreement in `judges.py`; `test_eval_scorers.py`).
  ExPerT 3c/3d per matched pair by default, `combined` as in ER 2025 selectable (D-043).
- [x] **M6 Lifecycle cases L1–L3, probes, reference scorer.** *Stop and ask* before freezing probes.
  *Status:* done; probes of L1–L3 and the references of L2/L3 approved by the owner (December 2026) and frozen.
  L1 is the demo case. L2 and L3 have references drafted by Claude (D-047), built and checked by
  `eval/tools/build_lifecycle_references.py`, and fake-provider fixtures from
  `eval/tools/build_lifecycle_fixtures.py`, so Q6, Q7 and Q9 run offline on all three cases. L2-P6 was corrected
  before freezing (`Server` is a concrete type in the L2 reference, so only abstract parents are excluded).
- [x] **M7 Aggregation and tables A–C, exports.** *Check:* golden CSV / tex from a fake experiment.
  *Status:* done (`aggregate.py`, `tables.py`, `export.py`; golden files in `tests/unit/golden/eval/`, regenerate
  with `MALC_UPDATE_GOLDEN=1`). Q2b also runs the compiler scorer, so table A shows the re-scored ER 2025 outputs.
- [x] **M8 UI Evaluation section** (FR-32–FR-35). *Check:* click-through with the fake provider.
  *Status:* done (`frontend/src/pages/EvalPage.tsx` at `/eval`, header link "Evaluation"; tabs cases,
  experiments, progress, results, judges, export). Evaluation runs carry a banner in the workspace and a marker in
  the run list. Click-through with the fake provider: Q1 created, dry run, pilot, full batch, scored, table A and
  chart shown, run opened from the progress table; no console errors. The image now ships `eval/` (`MALC_EVAL_DIR`).
- [x] **M9 API and CLI** (FR-36, FR-37). *Check:* API tests; `eval run Q1 --pilot` with fake provider.
  *Status:* done (`api/eval_routes.py`, `evaluation/service.py`, `eval_cli.py`; `tests/unit/test_eval_api.py`).
  `eval run Q1 --pilot --fake` runs offline (`--fake`: fake generators and judges). Keys per request:
  `X-Eval-Key-Gemini|Anthropic|Openai`. `eval/run_stage1_eval.py` removed.
- [x] ~~**M10 Pilot with real providers**~~ (integration): one technique, one repetition, three generators,
  three judges; record cost; report the cost estimate for the full batch to the owner.
  *Status:* dropped by the owner (December 2026); not needed.

### Follow-up (owner feedback, December 2026)
- [x] **M11 Live progress and interrupted experiments (D-048).** The evaluation looked like an endless loop: a
  worker thread that was starved (Cloud Run request-based CPU) or killed (restart, new revision) left the
  experiment `running` forever and the UI polled forever. Experiments now store the owning worker and a
  heartbeat; a running experiment without a live worker becomes `interrupted` (finished units kept, Start
  resumes). Units carry their current step and timing; the experiment keeps an activity log (steps, every model
  call with tokens and latency, scoring progress). Deployment uses `--no-cpu-throttling`.
  *Check:* unit tests for interruption, resume and the log; click-through of the progress view.
- [x] **M12 Projects (D-049).** A project groups runs and their branches; created first, runs are started in it.
  Branches inherit the project; runs can be moved; evaluation experiments get their own project. The project
  never enters context. *Check:* `tests/unit/test_projects.py`; click-through of the runs page.
- [x] **M13 Case descriptions and downloadable sources.** Every case explains its purpose, sources and
  references; source documents and references can be downloaded (single files and a zip per case).
  `case.yaml` gains `purpose`, `sources` (title, URL, files, note) and `file_notes`; downloads at
  `GET /v1/eval/cases/{id}/download[/{name}]` (a folder or the whole case as a zip with a generated README;
  fake-provider fixtures are left out). *Check:* a unit test requires a purpose, sources and a note for every
  file of every case; download test; click-through of the Cases tab.
- [x] **M14 Process documentation.** `docs/evaluation_process.md` (linked from `docs/evaluation.md`) describes the
  evaluation as a process (from case to table), with the states of an experiment and a unit, the progress view
  and resuming.

### Follow-up 2 (owner feedback, 6 December 2026)
- [x] **M15 Prompt transparency (D-050).** Every model call of a run and every judge call is stored as sent and
  answered and can be opened from the token ledger and the Judges tab; a Prompts page lists every system prompt
  and template of the copilots, the shared steps, the MAL-LLM baseline and the judges.
  *Check:* `tests/unit/test_prompt_transparency.py`; click-through of the ledger, Judges tab and Prompts page.
- [x] **M16 Reference models as runs (D-051).** "Open as run" for L1–L3 creates a validated, approved and
  simulated run from the reference. The L1–L3 file notes no longer claim that Q6 uses the reference language.
  *Check:* `tests/unit/test_reference_run.py`; click-through of the Cases tab.

### Follow-up 3 (owner feedback, 12 December 2026)
- [x] **M17 Experiment settings as a form.** The JSON overrides field in the Experiments tab is replaced by a form
  prefilled from the template: repetitions, cases, generator models, pipeline, repair loop, retrieval, context
  mode and judges as checkboxes (models without a key are marked), buttons "As in the template" and "Offline
  test (no cost)", and a live count of units. The form sends only what differs from the template, so the API
  and the templates are unchanged; the sent changes stay visible as JSON under a collapsed details element.
  *Check:* form tests in `frontend/src/lib/lib.test.ts`; click-through creating an offline Q1 experiment.
- [x] **M18 Fixes from the first real Q1 pilot (D-052).** Claude: a schema too large for constrained decoding
  is sent in the prompt instead (historical baseline); OpenAI light model `gpt-6.1-terra` (`gpt-5-mini` shut
  down); pilot results can be shown in the Results tab ("Pilot results", marked in the footer).
  *Check:* `tests/unit/test_providers_wire.py` (fallback and no retry on other 400s);
  `test_pilot_runs_one_unit_per_condition` (pilot table).
- [x] **M19 Experiment context on every tab.** A bar above Experiments, Progress, Results, Judges and Export
  names the selected experiment (status, cases, conditions, link to its runs); the choice of experiment, tab and
  unit is part of the URL, so the way back from a run keeps it; without a choice the running or last active
  experiment opens. Progress has a case filter; an evaluation run links back to its experiment and unit.
  *Check:* context tests in `frontend/src/lib/lib.test.ts`; click-through run → back to the experiment.
- [x] **M20 Projects for experiments (D-053).** Project switcher in the header; an experiment created in a
  project puts its runs there and the Evaluation page lists the experiments of the current project; full-width
  activity log with download.
  *Check:* `test_experiment_runs_go_to_the_chosen_project`, `test_experiment_in_a_user_project_over_the_api`;
  e2e specs; click-through project → experiment → pilot → Runs page.
- [x] **M21 Explanations in the tabs.** "How to read this" boxes: Results (cell notation median [repetitions]
  (judges), judge-matrix headline, ER 2025 rows, every column of tables A–C), Judges (alpha and its 0.4
  threshold, lenient/strict, uncertain, self vs. other family), Progress (unit states).
  *Check:* click-through of the three tabs.

- [x] **M22 Study E5 support in the tool (D-054).** Analyst report as numbers only: metrics and attack paths
  without explanations and linked decisions (checkbox "Numbers only", URL `?links=off`, `GET …/simulation/report?links=false`); time from
  "ready for gate" to each gate decision, computed from LCO timestamps (gate log in the LCO panel,
  `GET /v1/runs/{id}/gate-times[?format=csv]`).
  *Check:* `tests/unit/test_gate_timing.py`; `test_api_full_flow` (report without links, gate times).
- [x] **M23 Study E5 replay case (D-055).** `eval/study/E5/fixtures`, built from L3 by
  `eval/study/E5/build_fixtures.py`: injected faults F1 (instance) and F2 (simulation) that pass every
  validator, neutral copilot texts, a contested decision and an open question in stage 1, answers for the
  covered interventions; fixture rounds in the fake provider serve the corrected artifact on a second call;
  `check_replay.py` replays every covered path. L3 itself stays unchanged.
  *Check:* `tests/unit/test_study_e5.py`; `uv run python eval/study/E5/check_replay.py`.
- [x] **M24 Runs from a use case.** The New run dialog loads a lifecycle case (L1–L3): name and intent from
  its threat report; the run remembers the case in the browser, and stages 2 and 3 offer "Insert … from
  <case>" for its system description and analysis question. Inputs are pasted text as before (nothing new in the
  LCO); with the study fixtures this starts the E5 run in two clicks.
  *Check:* use-case tests in `frontend/src/lib/lib.test.ts`; click-through New run → L3 → stage 2 insert.
- [x] **M25 Newest models selectable (D-056).** The settings dialog offers the newest models of Gemini, Claude
  and OpenAI next to the unchanged defaults (`config.EXTRA_MODELS`).
  *Check:* `test_newest_models_are_offered_next_to_the_defaults`.
- [x] **M26 Replay mode switch (D-057).** Settings dialog switch "Replay mode (fake)" with replay sets
  `replay:e5-study` and `replay:demo`; works on a server started with a real provider.
  *Check:* `test_replay_mode_can_be_switched_on_without_a_fake_server`; click-through on a Gemini-configured server.
- [x] **M27 Replay corrects only named faults (D-058).** Conditional round fixtures (`*.when.json`); E5 corrects
  F1/F2 only for a refinement that names them, keeps hand corrections.
  *Check:* `test_a_round_with_a_condition_answers_only_when_it_holds`; `check_replay.py` scenarios E and F.
- [x] **M28 ExPerT alignment combined by default (D-066).** 3c/3d once over all matched evidence instead of per
  pair; the dry run counts 5 judge calls per artefact and judge instead of 3 + 2 × pairs.
  *Check:* `test_dry_run_counts_expert_calls`.
- [x] **M29 Evaluation fixes after the first Q1 run (D-067).** OpenAI judge without temperature; failed judges
  shown (log, Judges and Results tabs, "Score again") and left out of the agreement's judge list; OpenAI
  structured output strict; manifest with commit build argument, explicit temperatures and retrieval; export
  with tables A-C, ER 2025 reference and judge status; retrieval "on" refused without an index.
  Q3 on T1–T5 with the cheap model (new factor `model`: main | cheap); case R kept for the ER 2025
  comparison (D-068). Q1 retrieval off and sequential, Q2 main model × {copilot, baseline}, table B as
  decomposition a (Q2b) / b (baseline) / c (copilot), first-attempt compile rate in table A, Q6b, offline
  baseline fixtures for T1–T5 (`eval/tools/baseline_fixture_from_mal.py`), protocol
  `docs/evaluation_protocol.md` (D-069).
  *Check:* `test_a_failing_judge_is_reported_not_silently_dropped`, `test_model_factor_picks_the_cheap_model`,
  `test_retrieval_on_is_refused_when_retrieval_is_not_available`,
  `test_openai_judge_sends_no_temperature_by_default`, `test_openai_strict_schema_*`,
  `test_export_is_deterministic_and_complete`.
- [x] **M30 Evaluation as list and experiment page (D-075); cheap model fixed (D-076).** `/eval` list with
  reference cases behind a switch, `/eval/new` form page, `/eval/<id>` with header actions and the tabs Run,
  Results, Judges (FR-33). The factor level "cheap" on the main provider is `eval_cheap_model`
  (`gpt-6.1-terra`), independent of the cheap model of ordinary runs; editable on *Server settings*.
  *Check:* `frontend/e2e/resets.spec.ts`, `lib.test.ts` (evaluation context),
  `test_evaluation_main_is_pinned_without_any_deployment_setting`.
- [x] **M31 Delete evaluation experiments with their runs (D-077).** `DELETE /v1/eval/experiments/{id}`, CLI
  `eval delete`, a delete action with confirmation in the experiment list, in the experiment header and on an
  evaluation run in the runs list. Removes the runs, recordings, raw judge answers, score records, the
  experiment document and an empty own project `eval-<id>`; refused while running (`EXPERIMENT_STILL_RUNNING`)
  and while another experiment analyses its runs (`EXPERIMENT_IN_USE`).
  *Check:* `tests/unit/test_eval_delete.py`, `frontend/e2e/delete-experiment.spec.ts`.
- [x] **M32 Six use cases replace Q1–Q10 (D-079).** Templates A-SYN, A-ROLE, A-SEM, A-CAL, B-ADH, B-OVR;
  pipeline `baseline_rolefix`; scorers `legacy_defects` and `override_probe`; pinned models per provider
  (`models`), `pilot`, `hypotheses`, `fixed_stage: reference` with reference decisions for L1–L3; perturbation
  `override_reference_decision`; tables A, B (per judge, sign agreement), C, P, D with companions (`also`);
  `eval score --scorer`; UI table and companion selection; protocol rewritten.
  *Check:* `tests/unit/test_eval_tables.py` (golden A, B, C, P, D), `tests/unit/test_eval_lifecycle.py`,
  `test_templates_are_the_six_use_cases`, `test_baseline_rolefix_puts_the_roles_on_the_notebook_side`,
  `test_silent_defect_counts`, `test_templates_follow_the_protocol`.
- [x] **M33 Paper evaluation with one button (D-080).** **Run paper evaluation** on `/eval` with use-case
  selection, pilots only and offline options; `GET /v1/eval/suite`, `POST /v1/eval/suite/start|stop`, CLI
  `eval suite`; protocol order, finished experiments skipped, progress banner with Stop.
  *Check:* `tests/unit/test_eval_suite.py`, `frontend/e2e/paper-suite.spec.ts`.
- [x] **M34 Commit reconstruction for A-ROLE/A-CAL (D-082); streamed exports (D-083).**
  `eval/tools/match_manifest_commit.py` lists the commits that match all prompt hashes of a manifest; export
  zip written to a spooled file and streamed.
  *Check:* `tests/unit/test_match_manifest_commit.py`, `test_experiment_lifecycle_over_the_api` (no
  `Content-Length` on the export).
- [x] **M35 Offline replay confirms the commit of A-ROLE/A-CAL (D-082).** `eval/tools/replay_export.py`
  replays an unpacked export on the checked-out code (recorded answers as fixtures, stored judge answers) and
  compares artifact sha256, score records and judge call records; result for 168f143 in
  `docs/notes/commit_reconstruction_A-ROLE_A-CAL.md`.
  *Check:* `tests/unit/test_replay_export.py` (identical replay; a changed judge prompt is detected).
- [x] **M36 Documentation ablation B-DOC / B-DOC-OVR and info-field measurement (D-085).** Templates
  `B-DOC` and `B-DOC-OVR` (B-ADH / B-OVR on the reference language without user info,
  `reference_documentation: stripped`), offline glossary fixtures, tables C, P, D named after the use case,
  both in the paper suite; `eval/tools/measure_info_fields.py` with `eval/measurements/info_fields.json` and
  `docs/notes/info_fields.md`; protocol §1, §3, §4, §5 updated. The runs with the main model are the owner's.
  *Check:* `tests/unit/test_eval_lifecycle.py` (B-DOC per case, B-DOC-OVR, stripping, fixtures current),
  `test_templates_are_the_use_cases` (unchanged manifest hash of B-ADH), `measure_info_fields.py --check`.

## 8. Definition of done
M1–M9 ticked; the six use cases (D-079) runnable from UI and CLI with the fake provider; tables A and B
reproduce the ER 2025 reference rows exactly; normal runs unchanged. (M10 dropped by the owner.)

## 9. Stop and ask the owner if
- The legacy prompt or schema cannot be run unchanged with Claude or OpenAI (M4).
- Probes for L1–L3 are ready to freeze (M6).
- The cost estimate of M10 exceeds the agreed budget.
- A judge's agreement with the other two is very low (alpha < 0.4) on the pilot: change of prompts or judges is
  a decision about the paper's method.

## 10. Decisions to record in DECISIONS.md
- **D-043 LLM judges for evaluation.** Three judge families, headline = mean of non-self judges, no human
  scoring; agreement reported. Rationale: removes the homologous-model bias named in ER 2025 and keeps scoring
  reproducible.
- **D-044 Historical MAL-LLM baseline as prompt only.** Legacy system prompt and schema, single call, no
  retrieval and no compiler loop; replaces the Base-LLM of ER 2025 as baseline for new runs.
- **D-045 Context mode for ablation.** `full` / `artifact_only` / `no_decisions` selectable for evaluation runs
  only; default and normal runs stay `full`.
