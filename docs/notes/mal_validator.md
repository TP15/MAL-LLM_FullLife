# The stage-1 validator (ADR D-017)

[`validators/malc.py`](../../src/mal_copilot/validators/malc.py) decides whether a generated
language may pass gate 1. It is deterministic and independent of the LLM.

| Layer | Implementation | Diagnostic code | Example message |
|---|---|---|---|
| Syntax | tree-sitter MAL grammar (`maltoolbox.language.compiler.lang.PARSER`); every `ERROR`/`MISSING` node | `MALC_SYNTAX` | `unexpected input near '| a ->'` (line 5) |
| Semantics | mal-toolbox compiler + analyser | `MALC_SEMANTIC`, `MALC_DISTRIBUTION` | `Field 'hosts' not defined for asset 'Network'` |
| Language graph | `LanguageGraph(spec)` | `MALC_LANGUAGE_GRAPH` | exceptions while building the graph |
| Reference compiler (optional) | `malc` binary at `MALC_MALC_PATH` | `MALC_BINARY` | stderr lines containing "error" |
| JSON representation | Pydantic validation of the LLM answer | `SCHEMA_*` (e.g. `SCHEMA_MISSING`) | `Field required` at `categories.0.assets` |

Why mal-toolbox instead of the reference `malc` binary (used by the original MAL-LLM)? The Python
compiler is the one later used to build attack graphs, so a language that passes gate 1 is
guaranteed to be usable by stages 2 and 3; it also needs no Java/binary in the Cloud Run image. The
reference compiler can be added as an additional layer for experiments that must match MAL-LLM
exactly (the `validator_version` field records which layers ran, e.g. `maltoolbox-2.11.0+malc:…`).

Known limitation: the analyser stops at the first semantic error, so a repair round fixes one
semantic problem at a time; syntax errors are reported collectively (up to 20).
