**Table A. Case R: new stage 1, historical MAL-LLM and its role fix vs. ER 2025**

| Method | Compiles 1st attempt | Syntax errors | Semantic errors (strict) | Semantic errors (lenient) | Silent defects | Time [s] | Lines | Assets | n |
|---|---|---|---|---|---|---|---|---|---|
| Base-LLM (ER 2025) | – | 25 | 6 | – | – | 80 | – | – | 1 |
| Base-LLM (ER 2025, re-scored) | – | 2 | 4.3 (2.0–7.0) | 4.3 (2.0–7.0) | – | – | – | – | 1 |
| MAL-LLM (ER 2025) | – | 0 | 1 | – | – | 255 | – | – | 1 |
| MAL-LLM (ER 2025, re-scored) | – | 1 | 8.3 (5.0–10.0) | 8.3 (5.0–10.0) | – | – | – | – | 1 |
| fake · historical MAL-LLM | 0/2 | 1 | 8.3 (5.0–10.0) | 8.3 (5.0–10.0) | 6 | 0 | 37 | 4 | 2 |
| fake · historical MAL-LLM, role fix | 2/2 | 0 | 8.3 (5.0–10.0) | 8.3 (5.0–10.0) | 6 | 0 | 37 | 4 | 2 |
| fake · new stage 1 | 2/2 | 0 | 8.3 (5.0–10.0) | 8.3 (5.0–10.0) | – | 0 | 90 | 4 | 2 |

_Experiment A-SYN; manifest <hash>; commit 0000000000000000000000000000000000000000._  
_Experiment A-ROLE; manifest <hash>; commit 0000000000000000000000000000000000000000._  
_Experiment A-CAL; manifest <hash>; commit 0000000000000000000000000000000000000000._  
_ER 2025 rows: published values (Table 1 of ER 2025); human participants are not part of the evaluation (D-046). Re-scored rows: the stored ER 2025 outputs scored by the current judges (A-CAL)._  
_Compiles 1st attempt: runs whose first generated language passed the validator, of all runs (headline: the baseline has a single call). Role fix (A-ROLE): the same historical prompt and schema with the association line of the ER 2025 notebook, identical for every model (D-044, D-079)._  
_Syntax errors: error diagnostics of the independent stage-1 validator on the final language. Semantic errors: 20 minus present requirements, strict and lenient separately, judge-matrix headline (judges of the other families; range of the single judges in parentheses). Silent defects: AND -> OR, unknown step types, TTC order, variance as standard deviation, dropped TTC parameters in the baseline answers (deterministic, no compiler sees them). Time: summed model latency._
