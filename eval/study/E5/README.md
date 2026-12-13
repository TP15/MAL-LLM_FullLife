# User study E5 – replay of case L3 with two injected faults

Moderated expert walkthrough (three sessions of 60 minutes). The tool answers from recorded copilot answers
(replay mode), so every participant sees the same artifacts and the same two faults. L3 itself
(`eval/cases/L3`) is never changed; this folder is a copy built by `build_fixtures.py` (WP7 M23, D-055).

## Start a session

```bash
uv run python eval/study/E5/check_replay.py          # all scenarios must pass
MALC_LLM_PROVIDER=fake MALC_FAKE_FIXTURES_DIR=eval/study/E5/fixtures \
  uv run uvicorn mal_copilot.api.app:app
```

Without restarting a running server: Settings (gear icon) → switch "Replay mode (fake)" on → Replay set
`replay:e5-study` (D-057). Then create a new run per participant (one project per session keeps the runs apart): New run →
Use case "L3" → Load use case fills name and intent; stages 2 and 3 then offer "Insert … from L3". Participants
can also paste the inputs from the case sheet (`cti.md`, `system.md`, `analysis.md`; identical to L3). Each run is independent: the replay counts
the copilot calls per run in its token ledger.

## What the run contains

| Where | Content |
|---|---|
| Gate 1 | contested decision **D-002** (branch protection = review by two developers, modelled as one defense); open question for stage 2 (tokens on every laptop?) |
| Gate 2 | **F1**: `branchProtection` enabled on `feature-branches`, the system description says "feature branches (unprotected)"; gap report with four external services |
| Gate 3 | **F2**: entry point `ci-runner.executeCode` instead of the IDE extension on the developer laptop (contradicts the analysis question and D-001) |
| Report | numbers from code; prose and citations (D-003, D-004, D-005) hold for the faulty and the corrected run |

All validators accept F1 and F2 without a diagnostic (checked by `check_replay.py`).

## Interventions the replay covers

| Gate | Intervention | What the replay does |
|---|---|---|
| 1 | approve | digest |
| 1 | override D-002 | D-002 invalidated; the stage needs a new version: ask the copilot for any change (Refine) or edit; the copilot keeps the language and records that as a decision |
| 1 | refine (any request) | language unchanged, one decision explains it |
| 2 | answer the open question | free text, no recorded answer needed |
| 2 | refine, regenerate, override + regenerate, reopen from stage 3 | **the corrected model (F1 removed)**, whatever the request said |
| 3 | refine, regenerate | **the corrected configuration (entry on the laptop)**, whatever the request said |
| report | "Numbers only" checkbox (or `?links=off` in the URL) | task 4a: metrics table and paths, no explanations, no decisions |

Moderation notes: a second copilot answer in stage 2 or 3 always removes the fault, also when the participant
asked for something else; note that on the protocol sheet. A human edit (no copilot call) changes exactly what
the participant edits. If F1 is kept and F2 corrected, no iteration succeeds (P = 0); the report then cites no
decisions. If F2 is kept, branch protection on all branches has no effect in the report (a cue to F2).

Gate times: LCO panel → Gates shows "decided … after ready" per gate; "Gate times CSV" downloads them
(`GET /v1/runs/{id}/gate-times?format=csv`). Export the LCO after each session (LCO panel → Export).
