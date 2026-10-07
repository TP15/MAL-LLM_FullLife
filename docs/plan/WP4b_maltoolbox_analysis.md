# WP4b — mal-toolbox: instance-model validation and attack-graph analysis

> Extends WP4 (stage 2). Depends on WP2–WP4; reads the stage-3 configuration (WP5) if one exists.
> Decisions: D-007, D-021, D-024, D-026, D-027, D-028. Reference: mal-toolbox 2.11.0 usage guide (owner upload,
> October 2026), findings in `docs/notes/maltoolbox_api.md`.

## Goal
Use mal-toolbox as an independent, deterministic instrument for two jobs:

1. **Validate instance models** in mal-toolbox format against a MAL language – not only the models produced by the
   stage-2 copilot, but any model file (hand-written, exported by another tool, produced by an older pipeline run).
2. **Analyse the attack graph** of a validated instance model *qualitatively*, i.e. without sampling
   time-to-compromise: which attack steps an attacker can reach at all, how many steps deep they are, which defenses
   cut an attacker off from a target, and what changes when the network is segmented.

The analyses complement the Monte Carlo engine of WP5 (which answers "how likely, how fast") with exact,
reproducible yes/no answers ("possible at all", "which defense is sufficient"). Every number they produce comes from
deterministic code, so stage-3 reports and the paper can cite them.

## Non-goals
No LLM in this work package. No change of the stage-2 gate or the stage-3 simulation engine (the owner will give more
context on the simulation method; see *Stop and ask*). No mal-simulator dependency.

## Target layout
```
src/mal_copilot/validators/toolbox_model.py   # ToolboxModelChecker: any mal-toolbox model file vs. a language
src/mal_copilot/analysis/
  semantics.py      # step classification and defense/existence states read from the attack graph
  reachability.py   # qualitative MAL reachability (least fixpoint), attack depth, witness, over-approximation
  defenses.py       # single-defense impact and minimal blocking defense sets
  whatif.py         # association cuts via partially_regenerate_graph
  paths.py          # path enumeration with the mal-toolbox pattern finder
  report.py         # ToolboxAnalysis (Pydantic) + Markdown rendering; run_analysis()
docs/notes/maltoolbox_api.md
```

## Milestones
- [x] **M1 Toolbox model validator.** Probe the installed mal-toolbox 2.11.0 (loading, error behaviour, defaults,
  partial regeneration) and record the findings in `docs/notes/maltoolbox_api.md`. `ToolboxModelChecker` reads a
  model file (JSON or YAML) and checks it against a language *before* mal-toolbox loads it, because the toolbox
  silently accepts several faults and aborts at the first of the others. Stable `TBX_*` codes; afterwards the model
  is built and an attack graph generated (`TBX_TOOLBOX` on failure). *Tests:* one test per code, the demo model is
  clean, a model that mal-toolbox accepts silently is rejected.
- [x] **M2 Qualitative reachability.** Least-fixpoint reachability with MAL semantics on the attack graph (D-027):
  OR steps need one reached attack-step parent, AND steps all of them and no blocking condition (enabled defense,
  false existence step). Per step the attack depth (OR = min, AND = max over parents, +1) and for targets a witness
  (the set of steps that realise it). Comparison with plain graph reachability (`attack_graph_to_nx`), which ignores
  AND semantics and defenses. *Tests:* hand-built graphs for OR/AND/defense/existence cases, the demo instance,
  over-approximation is a superset.
- [x] **M3 Defenses, what-if, paths.** For every defense that is not enabled: which targets become unreachable when
  it alone is enabled. Minimal blocking defense sets up to size `MALC_ANALYSIS_MAX_CUT_SIZE`. What-if association
  cuts: remove associations in a copy of the model, update the attack graph with `partially_regenerate_graph` and
  compare with the baseline. Path enumeration between two steps with the pattern finder (bounded by
  `MALC_ANALYSIS_MAX_PATH_HOPS`, `MALC_ANALYSIS_MAX_PATHS`). *Tests:* demo results, partial regeneration equals full
  regeneration, minimality of reported sets.
- [x] **M4 Report and integration.** `ToolboxAnalysis` (JSON) and Markdown rendering; CLI `mal-copilot toolbox
  validate | analyze | paths`; API `POST /v1/toolbox/validate`, `POST /v1/toolbox/analyze`,
  `GET /v1/runs/{id}/instance/analysis` (entry points and targets from the stage-3 configuration if present,
  otherwise from `@entrypoint` tags). The offline e2e writes `toolbox_analysis.json/.md` to the outputs;
  `cases/demo/expected/` gains both files as regression oracle. Docs updated. *Tests:* CLI and API happy paths,
  e2e regression.

## Definition of done
All milestones ticked; `ruff`, `mypy src`, unit tests and the offline e2e pass; the demo oracle is reproduced byte for
byte; the new codes and the reachability semantics are documented in `docs/notes/`.

## Stop and ask the owner if
- the analysis should become part of a gate (e.g. "stage 2 may not pass if no target is reachable") or of the
  Tier 0/1 context of stage 3 – both change what the paper claims about the protocol;
- the qualitative semantics should replace the OR-step treatment of the Monte Carlo engine (open point in
  `docs/notes/simulation_engine.md`) – this waits for the owner's simulation context.

## Implementation status (October 2026)
| Milestone | Status | Where |
|---|---|---|
| M1 | done | `validators/toolbox_model.py`, `docs/notes/maltoolbox_api.md`, `tests/unit/test_toolbox_model.py` |
| M2 | done | `analysis/semantics.py`, `analysis/reachability.py`, `tests/unit/test_analysis.py` |
| M3 | done | `analysis/defenses.py`, `analysis/whatif.py`, `analysis/paths.py`, `tests/unit/test_analysis.py` |
| M4 | done | `analysis/report.py`, `cli.py`, `api/app.py`, `pipeline.py`, `cases/demo/expected/toolbox_analysis.*` |
