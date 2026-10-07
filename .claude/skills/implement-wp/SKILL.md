---
name: implement-wp
description: Implement the next milestone of a work package from docs/plan (e.g. "/implement-wp WP3 M4")
disable-model-invocation: true
---
Implement work package milestone: $ARGUMENTS

1. Read `docs/plan/DECISIONS.md` and the matching spec in `docs/plan/` (WP2 → `WP2_*.md`, …).
   If no milestone was given, take the first unticked one. If an earlier milestone of the same WP or a
   dependency WP is unticked, say so and stop.
2. Check the spec's "Stop and ask" list and any OPEN decision the milestone depends on. If one applies, ask
   the owner before writing code.
3. Explore only the files this milestone touches (use a subagent for broad searches). For any external library,
   inspect the installed version's API instead of relying on memory; write findings to `docs/notes/`.
4. Present a short plan: files to create/change, tests to write, the verify command. Wait for approval.
5. Implement. Write the tests first where the spec lists them. Keep the unit suite offline.
6. Run the milestone's verify command plus `uv run ruff check . && uv run mypy src && uv run pytest -m "not integration"`.
   Fix root causes; never skip or weaken a test to make it pass. Show the command output as evidence.
7. Tick the milestone checkbox in the spec, add any new ADR to `DECISIONS.md`, and commit with
   `wpN-mK: <summary>`.
8. If this was the last milestone of the WP, run the `spec-reviewer` subagent on the branch diff against the spec
   and report its findings.
9. End with: what was done, evidence, anything the owner must decide or provide next.
