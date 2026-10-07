# Stage-1 regression and provider comparison

This folder holds the inputs for `eval/run_stage1_eval.py` (WP3 M9).

```
inputs/<name>.md       scenario text given to stage 1 (e.g. the five MITRE CTI TTP descriptions of ER 2025)
originals/<name>.mal   language produced by the original MAL-LLM for the same input (optional)
```

The inputs of the ER 2025 evaluation are **not yet in the repository** - please add them here
(same file stem in both folders). Then run, for example:

```bash
uv run python eval/run_stage1_eval.py --providers gemini anthropic openai --repeats 3
uv run python eval/run_stage1_eval.py --providers gemini --strategy full     # ablation of D-008
```

Outputs: `results.csv` (one row per run) and `report.md` (summary per provider). Real API calls
are made; check the expected cost first. Every run is also stored as a complete LCO under
`.data/` (gitignored), so individual runs can be inspected with `mal-copilot runs show`.
