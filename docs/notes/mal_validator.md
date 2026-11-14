# The stage-1 validator (ADR D-017)

[`validators/malc.py`](../../src/mal_copilot/validators/malc.py) decides whether a generated
language may pass gate 1. It is deterministic and independent of the LLM.

| Layer | Implementation | Diagnostic code | Example message |
|---|---|---|---|
| Syntax | tree-sitter MAL grammar (`maltoolbox.language.compiler.lang.PARSER`); every `ERROR`/`MISSING` node | `MALC_SYNTAX` | `unexpected input near '| a ->'` (line 5) |
| Semantics | mal-toolbox compiler + analyser | `MALC_SEMANTIC`, `MALC_DISTRIBUTION` | `Field 'hosts' not defined for asset 'Network'` |
| Language graph | `LanguageGraph(spec)` | `MALC_LANGUAGE_GRAPH` | exceptions while building the graph |
| Reference compiler (optional) | `malc` 0.2.0 at `MALC_MALC_PATH` (bundled in the image) | `MALC_BINARY`, `MALC_BINARY_WARNING` | `analyzer: Field 'hosts' not defined for asset 'Network'` (line 12) |
| JSON representation | Pydantic validation of the LLM answer | `SCHEMA_*` (e.g. `SCHEMA_MISSING`) | `Field required` at `categories.0.assets` |

Why mal-toolbox instead of the reference `malc` binary (used by the original MAL-LLM)? The Python
compiler is the one later used to build attack graphs, so a language that passes gate 1 is
guaranteed to be usable by stages 2 and 3; it also needs no Java/binary in the Cloud Run image. The
reference compiler can be added as an additional layer for experiments that must match MAL-LLM
exactly (the `validator_version` field records which layers ran, e.g. `maltoolbox-2.11.0+malc:…`).

After a successful compilation, **lint checks** add warnings that do not block the gate but are
shown to the reviewer: `MAL_DEFENSE_GUARDS_OR_STEP` (a defense reaches an OR step and therefore
does not block it), `MAL_UNUSED_ASSOCIATION`, `MAL_EMPTY_ASSET`.

The schema of the JSON representation additionally rejects identifiers that malc reserves
(`C`, `I`, `A`, `E`, `let`, `include`, `abstract`, `asset`, `category`, `associations`, `extends`,
`info`), step expressions with characters that could break the `.mal` syntax, and TTC
distributions with the wrong number of parameters.

**Agreement with malc 0.2.0** (`tests/integration/test_compiler_agreement.py`, runs in CI with the
bundled binary): identical verdicts on 13 fault classes; malc output format
`[ANALYZER ERROR] <file:line:col> message` is parsed into diagnostics (recorded samples in
`tests/unit/fixtures/malc/`). See also [legacy_comparison.md](legacy_comparison.md).

**Base languages (D-039).** A language built on an imported base is one file: the extension, then the
flattened base after `// ===== BASE LANGUAGE`. Warnings that belong to the base are summarised as one
`BASE_LANGUAGE_WARNINGS` info. malc 0.2.0 cannot parse newer MAL syntax used by some bases (CadsLang:
`@hidden`, `effect`); if all malc errors lie in the base section and mal-toolbox compiled the language,
they become the info `MALC_BINARY_BASE_UNSUPPORTED` (checked by mal-toolbox only). Live check:
`tests/integration/test_base_language_live.py` (coreLang and CadsLang from GitHub).

Known limitation: the analyser stops at the first semantic error, so a repair round fixes one
semantic problem at a time; syntax errors are reported collectively (up to 20).
