# Implementation plan — how to work through it

| Order | Spec | Delivers |
|---|---|---|
| 1 | `WP2_spec_claude_code.md` | LCO schemas, gate protocol, storage, context assembler, LLM layer |
| 2 | `WP3_stage1_dsl_copilot.md` | Stage 1 in the pipeline (refactor of legacy MAL-LLM) |
| 3 | `WP4_stage2_instance_copilot.md` | Stage 2: conformant instance models + gap reports |
| 4 | `WP5_stage3_simulation_copilot.md` | Stage 3: config, simulation, metrics, cited report, E2E case study |
| 5 | `WP4b_maltoolbox_analysis.md` | mal-toolbox: validation of model files, qualitative attack-graph analysis |
| 6 | `WP7_evaluation_module.md` | Evaluation section: experiments Q1–Q10, scorers, LLM judges, paper tables |
| 7 | `WP8_refactoring.md` | Refactoring after the system review: engine semantics from mal-simulator, replay, UI resets |

Supporting files: `DECISIONS.md` (read first, every session), `GCP_SETUP.md` (cloud resources).

## Working rules
1. **One work package per branch** (`wp2-lco`, `wp3-stage1`, …), one commit per milestone.
2. **Explore → plan → implement → verify → commit** for each milestone. Start a milestone in plan mode.
3. **Every milestone has a check.** A milestone is done only when its tests / verify command pass and the output
   is shown as evidence.
4. **Fresh context per milestone** when the previous one was long; the spec checkboxes carry progress across
   sessions.
5. **Before marking a WP done**, run the `spec-reviewer` subagent against the spec.
6. **Stop-and-ask** items in each spec are mandatory pauses, not suggestions.

## Starting a session
Use the skill: `/implement-wp WP2 M1` (or `WP3`, … — without a milestone it picks the first unticked one).
