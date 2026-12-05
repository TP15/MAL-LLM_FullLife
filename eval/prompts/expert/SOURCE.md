# ExPerT prompts (verbatim)

`3a.txt` – `3d.txt` are copied byte for byte from `TP15/MAL-LLM` (`EVAL_MAL/QUALEval/promptfor3a.txt` …
`promptfor3d.txt`, commit `17d0e31a550a0b9bce48fcef6cf46536e6c26bab`). Do not edit them: the ExPerT scorer
(`src/mal_copilot/evaluation/scorers/expert.py`) fills the placeholders and adds only the structured-output schema
(the providers need a JSON object at the root, so the aspect list of 3a is wrapped as `{"aspects": [...]}`).
The metric formulas (precision, recall, F1, level aggregation) are code, never prompt output.
