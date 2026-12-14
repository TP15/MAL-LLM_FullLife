**Table A. Case R: new stage 1 and historical MAL-LLM vs. ER 2025**

| Method | Compiles 1st attempt | Syntax errors | Semantic errors (strict) | Semantic errors (lenient) | Time [s] | Lines | Assets | n |
|---|---|---|---|---|---|---|---|---|
| Base-LLM (ER 2025) | – | 25 | 6 | – | 80 | – | – | 1 |
| Base-LLM (ER 2025, re-scored) | – | 2 | 4.3 (2.0–7.0) | 4.3 (2.0–7.0) | – | 67 | 4 | 1 |
| MAL-LLM (ER 2025) | – | 0 | 1 | – | 255 | – | – | 1 |
| MAL-LLM (ER 2025, re-scored) | – | 1 | 8.3 (5.0–10.0) | 8.3 (5.0–10.0) | – | 37 | 4 | 1 |
| fake · new stage 1 | 2/2 | 0 | 8.3 (5.0–10.0) | 8.3 (5.0–10.0) | 0 | 90 | 4 | 2 |
| fake · historical MAL-LLM | 0/2 | 1 | 8.3 (5.0–10.0) | 8.3 (5.0–10.0) | 0 | 37 | 4 | 2 |

_Experiment Q1; manifest <hash>; commit 0000000000000000000000000000000000000000._  
_ER 2025 rows: published values (Table 1 of ER 2025); human participants are not part of the evaluation (D-046)._  
_Compiles 1st attempt: runs whose first generated language passed the validator, of all runs (main measure: the baseline has a single call, D-069)._  
_Syntax errors of new rows: error diagnostics of the independent stage-1 validator on the final language. Semantic errors: 20 minus present requirements, judge-matrix headline (range of the single judges in parentheses). Time: summed model latency._
