# WP5 — Stage-3 copilot: simulation configuration, execution & report

> Depends on WP2 and WP4. Decisions: D-001, D-008, D-010 (OPEN — decide in M1), D-011.

## Goal
Translate the analyst's intent ("internet attacker with access to the DMZ — which paths reach the database, and
how do defenses X/Y change time-to-compromise?") into a validated simulation configuration, run a reproducible
Monte Carlo simulation, compute metrics deterministically, link findings to recorded design decisions, and
produce an analyst report whose numbers come from code and whose citations are checked.

## Inputs / outputs
- **In:** approved `mal_source` and `instance_model` (Tier 0), stage-1 and stage-2 digests (Tier 1), analysis
  intent (prose).
- **Out:** `sim_config`, `sim_results`, `metrics`, `analyst_report` artifacts; config decisions in the LCO.

## Target layout
```
src/mal_copilot/stages/stage3_sim/
  config_schema.py     # SimulationConfig (static) + dynamic literal tightening
  engine.py            # simulation backend (per D-010)
  job.py               # container entry point: run from blob refs, write results to blob store
  metrics.py           # deterministic aggregation
  linking.py           # findings → DesignDecisions
  report.py            # report schema, placeholder renderer, report validator
  service.py           # Stage3Service
src/mal_copilot/validators/sim_config.py
docs/notes/simulation_engine.md
Dockerfile.simjob
```

## Milestones
- [x] **M1 Investigate mal-simulator and decide D-010.** Install and pin mal-simulator. From the installed
  source, find out: scenario format, how entry points / attackers / defenses are set, whether TTCs are sampled
  from the language's distributions, how seeds work, what a run outputs (compromised steps, times?), how to run
  many iterations. Write `docs/notes/simulation_engine.md`.
  Decide D-010: use mal-simulator if it supports seeded TTC sampling and repeated runs with per-step compromise
  times; otherwise implement own propagation on the mal-toolbox attack graph (sample TTC per step; OR-step time =
  min over parents, AND-step time = max over parents, plus own TTC; defenses enabled → blocked). Update
  `DECISIONS.md`. **Stop and tell the owner which option and why before M4.**
- [x] **M2 `SimulationConfig`.** Static Pydantic model:
  `scenario_name` · `attackers[{name, entry_points[{asset_id, attack_step}]}]` ·
  `targets[{asset_id, attack_step}]` · `defense_states[{asset_id, defense, enabled}]` ·
  `ttc_overrides[{asset_id | asset_type, attack_step, distribution}]` (reuse stage-1 `TTCDistribution`) ·
  `variants[{name, defense_states}]` (D-011) · `monte_carlo{iterations, seed, time_horizon}` ·
  `rationale_notes[{about, note}]`. Plus `build_config_schema(view, instance)` that narrows `asset_id` to the
  instance's IDs and step/defense names to the language's names (combinations are checked in M3).
  *Tests:* schema literals match the fixture instance model.
- [x] **M3 `SimConfigValidator` (stage-3 validator).** Diagnostics: unknown asset · attack step not defined for
  that asset's type (incl. inherited) · unknown defense for type · invalid distribution parameters ·
  iterations / horizon out of configured bounds · duplicate variant names. Warnings: target unreachable from the
  entry points in the attack graph ignoring TTCs; entry point equals target. *Tests:* one fixture per code.
- [x] **M4 Engine & job.** `run(language, model, config, variant) -> RawResults` — per iteration, per target:
  compromise time or "not reached", plus the predecessor tree needed to reconstruct the earliest path.
  Same seed → identical results (test). All variants share seeds (common random numbers, D-011).
  `job.py` reads inputs by blob reference and writes `sim_results`; runnable locally in-process and as a
  container (`Dockerfile.simjob`, CPU only). Cloud Run Job deployment itself is WP6; document the command.
  *Tests:* tiny hand-checkable model where the expected TTC follows analytically (e.g. a chain of two
  exponential steps).
- [x] **M5 Metrics (deterministic).** Per variant and target: P(compromised within horizon), TTC mean / median /
  p10 / p90 over successful iterations, top-k most frequent earliest paths with frequency, deltas between
  variants and the baseline. Write `metrics` artifact as JSON with stable keys
  (e.g. `baseline.inst:db01.exfiltrate.p_success`). *Tests:* golden metrics on the M4 toy model.
- [x] **M6 Decision linking.** For each top path: collect qualified elements (asset types, attack steps,
  associations, instance assets) and match active `DesignDecision`s whose `affected_elements` intersect (prefix
  rule from WP2). Pure code. *Tests:* a decision on `assoc:NetworkAccess` links to a path crossing that
  association; invalidated decisions never link.
- [x] **M7 Config copilot.** `Stage3Service.configure(run_id, intent)`: context Tier 0 = `.mal` + instance model,
  Tier 1 = both digests; structured output with the dynamic schema; retry loop with validator diagnostics;
  config decisions from `rationale_notes` (D-009, `affected_elements` computed in code). `refine` / human edit as
  in WP3/WP4. After approval of the config at the gate: run the job, store results and metrics.
  Note: the human gate for stage 3 approves the **config before execution**; the report is reviewed afterwards
  and may trigger `override` + re-run.
- [x] **M8 Report copilot.** Structured output: sections → paragraphs with `text` and `cited_decisions[]`.
  Numbers only via placeholders `{{metric:<key>}}`; the renderer substitutes them from the metrics JSON.
  `ReportValidator`: every placeholder resolves; every cited decision exists, is active, and is in the linked set
  of the finding it explains; no digits in prose outside placeholders and IDs. Retry on violations. Render
  Markdown (and HTML). *Tests:* offline with fake fixtures, including a fixture that cites an invalidated
  decision (must fail) and one with a raw number in prose (must fail).
- [x] **M9 End-to-end case study (D5.3).** CLI `e2e --case cases/demo --llm fake` runs CTI → DSL → instance
  model → config → simulation → report with auto-approve flags for the demo only, and writes everything plus
  the LCO export to `out/<run_id>/`. Same with `--llm gemini` as an `integration` run; commit the report.
- [ ] **M10 Budget-aware degradation (optional, may move to WP6).** Per-run token budget from settings; when
  exceeded: disable Tier 2 → shorten Tier 1 to decisions linked to focus elements → stop and ask the human.
  Every degradation step is logged in the LCO.

## Definition of done
M1–M9 ticked; D-010 decided and documented; seeded runs reproducible; report validator tests pass; offline E2E
produces a report whose findings cite decision IDs from stages 1 and 2.

## Stop and ask the owner if
- D-010 needs a decision (always — see M1).
- The simulator cannot express defenses or TTC overrides the paper needs.
- The digit rule in M8 makes reports unreadable; propose an alternative instead of weakening it silently.

---

## Implementation status (October 2026)

| Milestone | Status | Where |
|---|---|---|
| M1 | done – **D-010 decided (own engine), owner confirmation pending** | `docs/notes/simulation_engine.md` |
| M2 | done | `stages/stage3_sim/config_schema.py` |
| M3 | done – one test per code | `validators/sim_config.py`, `tests/unit/test_stage3.py` |
| M4 | done – analytic test, seeds, CRN; job entry point + `Dockerfile.simjob` | `stages/stage3_sim/engine.py`, `job.py` |
| M5 | done – golden metrics for the demo | `stages/stage3_sim/metrics.py` |
| M6 | done (D-022) | `stages/stage3_sim/linking.py` |
| M7 | done – gate before execution; derived artifacts after the gate (D-020) | `stages/stage3_sim/service.py` |
| M8 | done – Markdown + minimal HTML | `stages/stage3_sim/report.py` |
| M9 | done offline (`mal-copilot e2e --case cases/demo --llm fake`); live variant `tests/integration/test_live.py::test_live_case_study` | `pipeline.py` |
| M10 | not implemented (optional) | – |
