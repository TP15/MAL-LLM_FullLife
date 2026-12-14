# WP8 — Refactoring after the system review (December 2026)

Source: system review of 13 December 2026 (owner request: "refactor everything you see", engine semantics
only from mal-toolbox/mal-simulator, every field that should reset does reset when a button is pressed).
No milestone changes a claim of the paper; behaviour changes are recorded as ADRs D-059 ff.

## Milestones

- [x] **M1 Engine semantics from mal-simulator (D-059).** The stage-3 engine takes blocking and necessity
  from mal-simulator (`node_is_blocked`, `calculate_necessity`) on the mal-toolbox attack graph instead of
  its own rules. Check: `tests/unit/test_semantics_agreement.py` (engine = qualitative reachability on demo,
  L1–L3 and a toy language with a guarded AND step, `E` and a defense on an OR step); demo and L1–L3 metrics
  identical apart from the engine version.
- [x] **M2 Replay conditions on named inputs (D-060).** Stage services pass the current artifact and the
  instruction of a refinement as `CallContext.sections`; the fake provider's round conditions read them
  instead of cutting the prompt at copied marker strings. Check: `test_study_e5.py`, `check_replay.py`.
- [x] **M3 One answer source per run (D-061).** The token ledger rejects a call whose source (live, a named
  replay set, the server's fixtures) differs from the run's earlier calls (HTTP 409 `ANSWER_SOURCE_MIXED`).
  Check: `test_llm_layer.py::test_a_run_never_mixes_recorded_and_live_answers`.
- [x] **M4 Origin of gate events (D-062).** Every gate event records where it came from (`ui`, `cli`,
  `eval`); the API refuses the reserved evaluation actor. Check: `test_ui_api.py`, `test_eval_lifecycle.py`.
- [x] **M5 Common stage-service skeleton.** Versioned storing, run results and human-edit decisions are
  implemented once in `StageService`; stage 3 records the source artifact of a manual edit like stages 1
  and 2. Check: unit tests, demo oracle unchanged.
- [x] **M6 API routers.** `api/app.py` split into stage routers; the duplicate route
  `simulation/configure` is removed (the UI and CLI use `simulation/generate` / the service); the legacy
  `/generate-mal` key handling goes through `llm_access`. Check: `test_e2e_and_api.py`, `test_ui_api.py`.
- [x] **M7 Evaluation engine split.** Pure helpers of `evaluation/experiments.py` (manifest hashes, prices,
  worker liveness) move to `evaluation/provenance.py` (the deployment already pins one instance with
  CPU always allocated, so the in-process worker stays as it is). Check: evaluation tests.
- [x] **M8 Frontend: fields reset with their action.** Every form is reset when its action finishes or is
  cancelled (evaluation: cancel and new start; stage inputs; dialogs); large pages split. Check: `npm run
  typecheck`, `npm test`, Playwright `demo.spec.ts` and `resets.spec.ts`; rules in `UI_spec.md` §11.
- [x] **M9 Dead code and stale documentation.** Check: docs reviewed, `ruff`, `mypy`.
- [x] **M10 Delete runs (D-063, owner request 14 December 2026).** `DELETE /v1/runs/{id}`, CLI
  `runs delete`, and a delete action with confirmation in the runs list remove the run document and its blobs.
  Branches keep working (they own copies of their blobs, D-041); runs of an evaluation experiment are refused.
  The UI client accepts empty 204 answers (this also fixes deleting a project). Check:
  `tests/unit/test_delete_run.py`, `npm test`, Playwright `delete-run.spec.ts`.
