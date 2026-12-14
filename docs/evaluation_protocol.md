# Evaluation protocol (fixed before the final runs)

This protocol fixes how the quantitative evaluation of the paper is run and counted. It is written
**before** Q2 and the lifecycle experiments run. The commit that adds or changes this file is its timestamp.
A change after results are known needs a new ADR that says why. Decisions: D-043, D-066 to D-069.

## 1. Claims and the experiments that test them

| Rank | Claim | Experiments |
|---|---|---|
| Core (RQ2/RQ3) | The LCO context handoff makes the downstream stages better than a file-only handoff | Q6 (main model), Q6b (second family), Q7, Q9; Q8 for context size |
| Secondary | The new stage 1 is at least as good as MAL-LLM of ER 2025 | Q1 (syntax, robustness over three families), Q2 with Q2b (semantics) |
| Supporting | Repair loop and retrieval contribute | Q3, Q4 |
| Supporting | Runs are reproducible | Q10 |
| No claim | Which model is best | – |

Models are varied only where that secures a claim: Q1 (three families) and Q6b (second family). Everything
else uses the main model.

## 2. Main model

**Criteria**, in this order:

1. A pinned version that is not marked preview.
2. Available through the revision rounds of a journal paper.
3. Cost.

The Q1 results are known. The choice must not depend on them in either direction.

| Candidate | Pinned version | Status (checked 14 Dec 2026) |
|---|---|---|
| Gemini 3.1 Pro | `gemini-3.1-pro-preview` | **Preview**: fails criterion 1 |
| Claude Opus 5.5 | `claude-opus-5-5` | Generally available |
| GPT-5.5 | `gpt-5.5-2026-04-23` (dated snapshot) | Snapshot listed by OpenAI; $5 / $30 per million input / output tokens |

**Decision (owner, 14 December 2026, D-070):** GPT-5.5, pinned snapshot **`gpt-5.5-2026-04-23`**.

Reasons:

- It is the only candidate with a dated snapshot.
- The headline judges (Claude and Gemini) both run at temperature 0. The OpenAI judge, which cannot run at temperature 0, only measures self-preference.
- The preview model Gemini serves only as a judge. Its answers are cached, so scores can be recomputed offline even if the model is withdrawn.

Configuration (D-071): none is needed in the deployment. The evaluation's factor level "main" is fixed in the
code (`eval_main_provider = openai`, `eval_main_model = gpt-5.5-2026-04-23`, overridable by
`MALC_EVAL_MAIN_PROVIDER` / `MALC_EVAL_MAIN_MODEL`), independent of the provider of ordinary runs
(`MALC_LLM_PROVIDER`, still the default of the app). The OpenAI judge is pinned to the same snapshot by default
(`MALC_EVAL_JUDGE_MODELS`). The OpenAI API key is entered in the UI settings as before, or provided by the server.
Offline (`MALC_LLM_PROVIDER=fake`) "main" stays the fake provider.

The other judges keep their configured defaults: `claude-opus-5-5` and `gemini-3.1-pro-preview`. Each run's manifest records every model. Q3 uses the cheap model `gpt-6.1-terra` of the same provider, also fixed in the code (`eval_cheap_model`, D-076; OpenAI offers no dated snapshot of it), and the manifest records it too.

**Consequences of the choice:**

- **Headline judges:** the headline comes from the two other families (D-043). The judge of the main model's family is reported only as a measure of self-preference.
- **OpenAI judge:** it runs without a temperature (D-067). As one of the headline judges it is the only non-deterministic one. If OpenAI is the main model, the OpenAI judge is reduced to the self-preference measure.
- **Q6b:** uses a family other than the main model's. With GPT-5.5 as main model, Q6b runs with Claude (`anthropic`), as configured.

## 3. Fixed settings

| Setting | Value |
|---|---|
| Repetitions | 5 per condition (Q1–Q4, Q6, Q6b, Q7, Q9) |
| Retrieval | Off in every experiment except Q4 (explicit in each template, D-073; the server setting does not matter). Q1 and Q2: off for both pipelines (the baseline has none). Q4 measures retrieval; the image is built with retrieval by default (D-072), without it the experiment is refused. |
| Generator temperature | Provider default (none sent), recorded in the manifest |
| Judges | `gemini`, `anthropic`, `openai`, at temperature 0, except OpenAI (provider default, D-067) |
| ExPerT alignment | `combined`, once over all matched evidence, as in ER 2025 (D-066) |
| Unit scheduling | Q1 sequential, one unit at a time, because the time per method is reported. Elsewhere one unit per provider at a time. |
| Manifest | Must contain the commit. An experiment created without one is not used. |

## 4. Counting rules

- **Compile rate (main stage-1 measure):** the share of runs whose first generated language passes the independent validator. A run that produced no language counts as failed. This is the fair comparison, because the baseline has a single call. The final pass rate after repair is reported next to it.
- **Failed generation:**
  - A failure caused by the harness is not a result of the method. Examples: HTTP or transport error, a parameter the provider rejects, an exhausted budget. The unit is repeated after the cause is fixed, and the cause is recorded.
  - Anything the model returned counts, including an answer that does not match the schema while structured output was enforced.
- **Semantic measures:** computed over the runs that produced a language. They are reported with their n, next to the compile rate.
- **Judges:**
  - Headline: the mean of the judges of the other families.
  - Majority: over the judges that gave a valid answer. A tie means "uncertain", reported as a count.
  - Agreement: Krippendorff's α per decision type, reported as is, including the ceiling effect on case R.
  - A failed judge must be scored again ("Score again") before tables are built. `judge_status.json` in the export must show no failures.
- **Case R:**
  - Strict and lenient semantic errors are reported separately. REQ-15 strict fails for every pipeline that does not use the name "AuthData".
  - Case R measures syntax. The semantic claim rests on Q2.
- **Table B (Q2):** the change is decomposed into three stages, all scored by the same judges:
  - a: the ER 2025 output (Q2b)
  - b: the historical prompt with the main model
  - c: the copilot with the main model

  a to b is model progress, and b to c is the method gain. The published ER 2025 F1 is used only to calibrate the judges.
- **Numbers:** every number in a table comes from code that reads stored runs. No number comes from a model.

## 5. Run order and checks

1. **Pilot of Q1** (one unit). In the export, check:
   - `commit` in `manifest.json`
   - `generator_models.openai.main` and `judge_models.openai` in `manifest.json`, both `gpt-5.5-2026-04-23`
   - for a deployment from the console: `commit` set (a Cloud Build trigger sets it from `COMMIT_SHA`)
   - `judge_status.json` without failures
   - `tables/A.*` with the ER 2025 rows
2. **Q1** in full.
3. **Q2b** scored again with all three judges (no generation).
4. **Q2** (main model × {copilot, baseline}).
5. **Pilot of Q3** with the cheap model. If the cheap model also compiles on the first attempt every time, Q3 cannot show anything, and it is replanned before the full run.
6. **Lifecycle:** L1–L3 exist with references and probes. The probes were approved by the owner and frozen (WP7 M6). Steps:
   1. Run a pilot of Q6 on one case first.
   2. Check that the probes discriminate. In `artifact_only` they must not be met almost always.
   3. If they do not discriminate, stop. Changing frozen probes is the owner's decision (WP7 §9).
   4. Then run Q6, Q6b, Q7 and Q9.
7. **Q4 and Q10** as additions.
