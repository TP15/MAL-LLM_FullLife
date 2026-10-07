# Demo case study: phishing → lateral movement → data exfiltration

A small, fictitious case that exercises all three stages and is used as the offline regression
test of the whole pipeline.

| File | Stage | Content |
|---|---|---|
| `cti.md` | 1 | incident report (CTI) – input of the DSL copilot |
| `system.md` | 2 | description of the shop's IT – input of the instance copilot (contains one component, the external payment provider, that the language cannot represent → gap) |
| `analysis.md` | 3 | analyst question incl. two defense variants (MFA, patching) |
| `fixtures/` | all | recorded LLM answers, layout `<stage>/<purpose>/<attempt>.json` (replayed by the `fake` provider) |
| `expected/` | all | expected outputs; `tests/unit/test_e2e_and_api.py` compares a fresh run byte by byte |

Run it:

```bash
uv run mal-copilot e2e --case cases/demo --llm fake --out out        # offline replay
uv run mal-copilot e2e --case cases/demo --llm anthropic --out out   # live (needs credentials)
```

Expected result (baseline): the customer database is exfiltrated within the horizon in about
99.6 % of the iterations; MFA on all accounts lowers this to about 72.5 % (only the exploitation
path remains), prompt patching of the database server alone has almost no effect because the
credential path stays open. See `expected/report.md`.

The qualitative mal-toolbox analysis (`expected/toolbox_analysis.md`) adds the exact counterpart:
the target is reachable in the baseline and in both variants; the only single defense that cuts
it off is encryption of the customer database, and patching the database server works only in
combination with awareness training or MFA.

Note: the fixtures were written by hand to illustrate the pipeline; they are not output of a real
model. Record real answers with `MALC_RECORD_FIXTURES_DIR` for empirical case studies.
