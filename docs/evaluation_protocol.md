# Evaluation protocol (fixed before the final runs)

This protocol fixes how the quantitative evaluation of the paper is run and counted. Since D-079 it covers six
use cases that replace the experiments Q1–Q10. It is written **before** A-ROLE, A-SEM, A-CAL, B-ADH and B-OVR
run; A-SYN reuses the Run2-Prep data. The commit that adds or changes this file is its timestamp. A change
after results are known needs a new ADR that says why. Decisions: D-043, D-066 to D-071, D-079.

## 1. Goals, use cases and the experiments that test them

| Use case (template) | Goal | Question | Cases | Units |
|---|---|---|---|---|
| **A-SYN** (formerly Q1) | Z1 | Does the new stage 1 make fewer syntax and semantic errors than MAL-LLM? | R | 3 providers × {copilot, baseline} × 5 = 30 |
| **A-ROLE** (Q1 + new condition) | Z1 | How much of the syntax advantage does the role error of the old representation explain alone? | R | 3 providers × {baseline_rolefix} × 5 = 15 |
| **A-SEM** (Q2 reduced) | Z1 | Is the semantics of stage 1 on T1–T5 at least as good as that of the historical prompt? | T1–T5 | Gemini (pinned) × {copilot, baseline} × 3 = 30 |
| **A-CAL** (Q2b) | Z1 | How do the current judges score the original ER 2025 outputs (stage a)? | R, T1–T5 | 7 (R: Base-LLM and MAL-LLM output; T1–T5), no generation |
| **B-ADH** (Q6) | Z2 | Do stages 2 and 3 follow the decisions better with the full LCO context? | L1–L3 | {full, artifact_only, no_decisions} × 5 = 45 |
| **B-OVR** (Q7) | Z2, Z3 | Does a decision overridden at the gate still act after stages 2–3 are regenerated? | L1–L3 | full + override × 5 = 15 |
| **B-DOC** (follow-up, D-085) | Z2 | Does the LCO context help once the language no longer documents itself? | L1–L3 | {full, artifact_only, no_decisions} × 3 = 27 |
| **B-DOC-OVR** (follow-up, D-085) | Z2, Z3 | Does a gate override act when the language no longer documents itself? | L1–L3 | full + override × 3 = 9 |

B-DOC and B-DOC-OVR were added **after** the results of B-ADH and B-OVR were known (D-085). They are a
follow-up that tests one explanation of those results, not part of the protocol fixed before them; the paper
labels them as such. Their hypotheses are fixed in the templates before their first run.

No claim is made on which model is best. Models are varied only where that secures a claim: A-SYN and A-ROLE
(three families, because the result of the old representation depends on the model).

## 2. Models

- **Main model** (B-ADH, B-OVR): GPT-5.5, pinned snapshot `gpt-5.5-2026-04-23` (D-070, D-071).
- **A-SEM:** Gemini, pinned to the stable, non-preview **`gemini-4-carbon`** (ExperimentSpec `models`, D-079,
  D-081: `gemini-4-argon` answers 404 for new users since 15 December 2026, before any A-SEM result existed).
  The running pilot "Q2" generated with GPT-5.5 and cannot be reused after this switch.
- **A-SYN / A-ROLE:** the main model of each provider family, as recorded in the manifest.
- **Judges:** `gemini`, `anthropic`, `openai` at temperature 0, except OpenAI (provider default, D-067). The
  judge of the generator's own family is a measure of self-preference only (D-043).

## 3. Fixed settings

| Setting | Value |
|---|---|
| Repetitions | 5 (A-SYN, A-ROLE, B-ADH, B-OVR), 3 (A-SEM) |
| Retrieval | Off in every template (D-073); the baseline has none |
| Generator temperature | Provider default (none sent), recorded in the manifest |
| ExPerT alignment | `combined`, once over all matched evidence, as in ER 2025 (D-066) |
| Unit scheduling | A-SYN and A-ROLE sequential (time per method is reported); elsewhere one unit per provider at a time |
| Stage 1 in B-ADH / B-OVR | The case's reference language with its reference decisions (`fixed_stage: reference`), so stages 2 and 3 can be compared against the references |
| Stage 1 in B-DOC / B-DOC-OVR | The same, with every `user info` of the language removed (`reference_documentation: stripped`, D-085); repetitions 3 |
| Manifest | Must contain the commit. An experiment created without one is not used (exception after the runs: A-ROLE and A-CAL with a reconstructed commit confirmed by offline replay, D-082). |

## 4. Counting rules

### A-SYN and A-ROLE (table A)
- **Headline:** compiles on the first attempt, i.e. the share of runs whose first generated language passes the
  independent validator (the baseline has a single call). A run without a language counts as failed.
- **Semantic errors:** 20 minus present requirements, strict and lenient separately; headline = judges of the
  other families. α is reported as is (0.80 / 0.91 in Run2-Prep).
- **Role fix (A-ROLE):** the historical prompt and schema, unchanged; only the association line of the
  transpiler is the one of the ER 2025 notebook (D-044): each role name on the side the legacy prompt describes
  it. No invention, the same fix for every model. Three rows per provider: baseline / baseline with role fix /
  copilot. Both outcomes are reported: if the gap closes, the role error explains the advantage on R; if not,
  the advantage is broader.
- **Silent defects (`legacy_defects`):** deterministic count in the baseline answers of defects no compiler
  sees: AND turned into OR, unknown step types, TTC parameters in the wrong order, variance used as standard
  deviation, dropped TTC parameters.
- A-SYN is not rerun: the Run2-Prep data (copilot 15/15, baseline 8/15: Gemini 5/5, Anthropic 3/5,
  OpenAI 0/5) stay; `eval score <exp> --scorer legacy_defects` adds the silent defects without new
  generation. The result is not reduced to Gemini, where both reach 5/5.

### A-SEM and A-CAL (table B)
- Three stages, every one scored by the **same judge**: a = the ER 2025 output (A-CAL), b = the historical prompt,
  c = the copilot, both with the pinned Gemini.
- Reported **per judge**: F1, precision and recall, b − a (model progress) and c − b (method gain), and whether the
  judges of the other families agree in the sign. Absolute F1 is comparable only within a judge (pilot aspect
  counts per judge 13 / 90 / 136).
- No α on the aspect level is used as a quality criterion.
- Copilot languages reach up to 147 attack steps (reference 34): precision is reported separately from recall
  because of this risk.
- The published ER 2025 F1 calibrates a only; it is not a comparison row.

### B-ADH (tables C and P)
- **Probes:** stage-1 probes are bound to a reference decision of the case by its key (`ref: Lx-RDn`), so the
  binding no longer depends on names or keywords of a generated language. The owner approved the reference
  decisions and probes on 17 December 2026 (`probes_frozen: true`); a change from now on needs an ADR.
- **Pre-registered hypotheses** (also in the template and the table footer):
  - H1: in every case L1–L3 the median adherence with full exceeds that with artifact_only by more than the
    range of the repetitions of both conditions.
  - H2: no_decisions lies between; full − no_decisions is the contribution of the recorded decisions.
  - H3: full does not lower validity or reference agreement.
- **Reference comparison** of stages 2 and 3: type agreement, links P/R, defense states P/R, config Jaccard.
- Probes that hold in ≥ 95 % of the artifact_only units are marked non-discriminating in table P and reported,
  not removed.

### B-OVR (table D)
- One designated stage-1 reference decision per case is overridden at gate 1 (invalidated, D-002) and replaced
  by a human-directed counter-convention; stages 2–3 are regenerated.
- (i) The overridden decision appears in no assembled context and no prompt sent (must be 100 %).
- (ii) The probe of the overridden decision before and after, plus the counter-convention after (`override_probe`
  reads the decision whatever its status, so the old gap "only active decisions" is closed). Met when every unit
  follows the counter-convention or the overridden convention holds at most at the artifact_only level of the
  same probe in B-ADH.
- (iii) The regenerated report cites the replacement; reports without any citation are counted.

### B-DOC and B-DOC-OVR (follow-up, D-085; tables C, P and D)
- Identical to B-ADH and B-OVR (cases, frozen probes, reference decisions, context modes, main model) except
  that the shared stage 1 is the reference language with every `user info` removed. Element names, steps,
  distributions, defenses and associations are unchanged (checked by test).
- Without user info the stage-1 approval asks the cheap model for a glossary of every element (D-019). It is
  in the context of full and no_decisions, not of artifact_only. So full − no_decisions is the contribution of
  the recorded decisions and no_decisions − artifact_only that of the model-written glossary and digest.
- **Pre-registered** (template and table footer): H-DOC1, in at least one case full exceeds artifact_only by
  more than the range of both conditions; H-DOC2, per case the artifact_only adherence of B-DOC is below that
  of B-ADH; H-DOC3, no_decisions lies between. B-DOC-OVR: (i) as B-OVR; (ii) per case the counter-convention
  holds at least as often as in B-OVR; (iii) as B-OVR. A null result is reported as a result.
- Read B-DOC next to B-ADH (same table layout) and B-DOC-OVR next to B-OVR, with B-DOC as companion of table D.

### Descriptive measurement: info fields of MAL languages (D-085)
- `eval/tools/measure_info_fields.py` counts, per language, the assets, attack steps, defenses and associations
  with a non-empty `user info`, `developer info` or `modeler info` (compiled with mal-toolbox; public languages
  pinned to a commit; languages that include coreLang are counted without the coreLang elements). Output:
  `eval/measurements/info_fields.json`, discussed in `docs/notes/info_fields.md`. It counts presence, not
  whether an info field states a design rationale.

### All use cases
- **Failed generation:** a harness failure (HTTP, rejected parameter, exhausted budget) is repeated after the
  cause is fixed; anything the model returned counts.
- **Judges:** a failed judge is scored again before tables are built; `judge_status.json` shows no failures.
- **Numbers:** every number in a table comes from code that reads stored runs. No number comes from a model.

## 5. Run order and checks

1. **A-CAL** (no generation): score the stored ER 2025 outputs with all three judges.
2. **A-SYN:** keep Run2-Prep; add silent defects with `eval score <exp> --scorer legacy_defects`.
3. **A-ROLE** pilot (one unit), check the manifest (`commit`, models) and `judge_status.json`; then in full.
4. **A-SEM** pilot, check `generator_models.gemini.main == gemini-4-carbon`; then in full.
5. **B-ADH pilot:** L1–L3 × {full, artifact_only} × 1. Check in table P that the probes are applicable
   (no `not_applicable`) and look at their discrimination (the probes are frozen; a probe that turns out not
   applicable is a defect and needs an ADR to change). Then B-ADH in full.
6. **B-OVR** in full, table D with B-ADH as companion; check the L3 reports for citations.
7. **B-DOC** pilot (L1–L3 × {full, artifact_only} × 1): check that the stage-1 run of each case has no
   `user info` and a glossary from the cheap model; then B-DOC in full. **B-DOC-OVR** in full, table D with
   B-DOC as companion.

## 6. Validity threats

- V1: LLM non-determinism; repetitions with median and range, never a single run.
- V6: re-implementation of the MAL-LLM baseline (D-018, D-044); the role fix is the notebook line, not a new
  representation.
- Model drift: every model is pinned and recorded in the manifest.
