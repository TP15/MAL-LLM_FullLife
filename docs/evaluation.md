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

## 2. Stage-1 regression against MAL-LLM and provider comparison

Script: [eval/run_stage1_eval.py](../eval/run_stage1_eval.py), inputs in `eval/regression/`
(see its README). Per input, provider and repetition it records first-attempt compilation, final
compilation after repair, attempts, element counts, Jaccard similarity of the element sets with the
original MAL-LLM output, tokens and latency.

```bash
uv run python eval/run_stage1_eval.py --providers gemini anthropic openai --repeats 3
```

Suggested reporting: table per provider (first-attempt and final compile rate, mean attempts,
tokens, latency) – this extends Table 1 of the ER 2025 paper with the repair loop and with
model-family comparison.

## 3. Ablations

| Factor | Switch | Question |
|---|---|---|
| Repair strategy | `MALC_RETRY_STRATEGY=patch|full` | do JSON-Patch repairs save tokens without reducing success? (D-008) |
| Repair budget | `MALC_MAX_RETRIES=0..n` | value of validator feedback |
| Provider / model | `MALC_LLM_PROVIDER`, `MALC_MODEL_MAIN` | model-family effect |
| Context | `assemble(..., focus_elements=…, include_current_stage_decisions=False)` | E2: effect of Tier 1 context on downstream quality |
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
