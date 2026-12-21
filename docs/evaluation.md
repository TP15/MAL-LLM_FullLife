# Evaluation guide

This guide lists the measurements the prototype supports and how to obtain them. It is meant as
the bridge between the code and the evaluation section of the paper.

## 1. Instrumentation available in every run

| Data | Where | Use |
|---|---|---|
| Artifact versions with validation results | LCO `artifacts` | first-attempt validity, number of repairs, diagnostic classes |
| Design decisions, origin (`copilot_proposed` / `human_directed`), invalidations | LCO `decisions`, `gate_events` | how often humans override copilot decisions |
| Open questions and gaps | LCO `open_questions`, `gap_report` artifact | coverage of the system description |
| Token ledger | LCO `token_ledger`, `mal-copilot ledger <run> --csv` | cost and latency per stage, purpose and attempt |
| Complete run export | `mal-copilot runs export <run> --out run.json` | archival, re-analysis, replay |

## 2. Evaluation module (WP7)

The process (steps, states of an experiment and a unit, progress view, resume) is described in
`docs/evaluation_process.md`. The quantitative evaluation of the paper runs in the evaluation module (`src/mal_copilot/evaluation/`,
spec `docs/plan/WP7_evaluation_module.md`). It compares the historical MAL-LLM process of ER 2025 (D-044) with the
new copilots; the reference cases are the gold standard (D-046). Cases live in `eval/cases/` (R: incident report
with the 20-requirement catalogue; T1–T5: MITRE techniques with enterpriseLang references; L1–L3: lifecycle
cases), the six use cases A-SYN, A-ROLE, A-SEM, A-CAL, B-ADH, B-OVR in `eval/experiments/` (D-079,
protocol `docs/evaluation_protocol.md`) with the follow-up ablations B-DOC, B-DOC-OVR (D-085), the ExPerT prompts in `eval/prompts/expert/` and the probe
predicates in `eval/probes/`.

```bash
uv run mal-copilot eval list                                   # templates, cases, experiments
uv run mal-copilot eval dry-run A-ROLE                         # runs, calls, tokens, cost per provider
uv run mal-copilot eval run A-ROLE --pilot                     # pilot (real providers: cost!)
uv run mal-copilot eval run A-ROLE --budget-tokens 2000000     # full batch with a cap
uv run mal-copilot eval run A-CAL                              # re-score the stored ER 2025 outputs
uv run mal-copilot eval score <exp> --scorer legacy_defects    # add one scorer to stored units (no generation)
uv run mal-copilot eval table A-SYN --table A --also A-ROLE --rescored A-CAL --format tex
uv run mal-copilot eval table A-SEM --table B --rescored A-CAL # per judge, sign agreement
uv run mal-copilot eval table B-ADH --table C                  # also: --table P (probes per context mode)
uv run mal-copilot eval table B-OVR --table D --also B-ADH     # override criteria (i)-(iii)
uv run mal-copilot eval table B-DOC --table C                  # same, language without user info (D-085)
uv run mal-copilot eval table B-DOC-OVR --table D --also B-DOC
uv run python eval/tools/measure_info_fields.py --check        # info fields of MAL languages (D-085)
uv run mal-copilot eval export A-SYN                           # zip archive for the paper
uv run mal-copilot eval run B-ADH --fake                       # offline: fake generators and judges
```

Units are ordinary runs tagged with `eval_tag`; gates are approved automatically (actor `eval-auto`) only after a
passing validator result. Judged scores (requirements, ExPerT) come from three judges, one per provider family;
the headline is the mean of the other-family judges, agreement is Krippendorff's alpha (D-043). Every model
answer is recorded per unit (offline replay) and every judge answer is a blob (recompute with
`eval score <exp> --offline --force`). Keys: server settings or, in the UI/API, the per-request headers
`X-Eval-Key-Gemini|Anthropic|Openai` (never stored). Prices for cost estimates: `MALC_EVAL_PRICES`
(`{"<model>": [input, output]}` per million tokens).

The former experiments Q1–Q10 are replaced by the six use cases (D-079); the repair and retrieval ablations
(former Q3/Q4) have no template any more and are not part of the paper's claims.

## 3. Ablations

| Factor | Switch | Question |
|---|---|---|
| Repair strategy | `MALC_RETRY_STRATEGY=patch|full` | do JSON-Patch repairs save tokens without reducing success? (D-008) |
| Repair budget | `MALC_MAX_RETRIES=0..n` | value of validator feedback |
| Provider / model | `MALC_LLM_PROVIDER`, `MALC_MODEL_MAIN` | model-family effect |
| Context | `MALC_CONTEXT_MODE=full|artifact_only|no_decisions` (D-045, evaluation runs only; B-ADH) | effect of the LCO context on downstream quality |
| Retrieval | `MALC_RAG_INDEX_PATH` set / unset | RAG contribution |

## 4. End-to-end case studies

A case study is a folder with `cti.md`, `system.md` and `analysis.md` (see `cases/demo/`). Run it
with a real model while recording all answers:

```bash
MALC_RECORD_FIXTURES_DIR=cases/<case>/fixtures \
  uv run mal-copilot e2e --case cases/<case> --llm anthropic --out out --storage local
```

Then commit the fixtures and the outputs; anyone can reproduce the run offline with `--llm fake`.
For a qualitative evaluation (e.g. with domain experts), use the interactive CLI/API so that the
experts perform the gate decisions themselves; their overrides and edits are recorded as
`human_directed` decisions.

## 5. Simulation results

`metrics.json` contains, per variant and target, success probability within the horizon, TTC
statistics (mean, median, P10, P90) over successful iterations, the most frequent critical paths
and the deltas to the baseline. Because variants share random numbers, the deltas are paired
comparisons; report the seed and the number of iterations. The analyst report explains the
results with design decisions that are linked to the paths in code, which makes the claim "the
report is grounded in recorded decisions" checkable.

## 6. Threats to validity to discuss

* LLM non-determinism: repeat runs (≥ 3) and report variance; fixtures make individual runs
  reproducible but do not remove sampling variance.
* Model drift: pin and report model IDs (the ledger stores them).
* Re-implementation of MAL-LLM (D-018): compare against the published outputs, not against the
  original code.
* Synthetic demo case: the demo is illustrative; claims require real case studies.
