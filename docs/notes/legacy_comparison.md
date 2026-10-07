# Comparison with the original MAL-LLM implementation

The original backend (ER 2025) is now part of the repository:
[`MAL-LLM Backend/deployment_folder/main.py`](../../MAL-LLM%20Backend/deployment_folder/main.py) with the
reference compiler `malc` 0.2.0 and the CAPEC FAISS index; the frontend is in `MAL-LLM Frontend/`.
This note records how the stage-1 copilot relates to it - what was kept, what was found to be
problematic in the original, and what the new implementation does differently. It is written as
input for the "artifact development" section of the paper.

## 1. What is kept

| Aspect | Original | MAL Copilot |
|---|---|---|
| Overall approach | JSON intermediate representation with constrained decoding → deterministic transpiler → compiler | same |
| Prompting strategy | role "structured language expert", field-by-field guide, dependency notes | same structure; rules "no attacker asset", "no empty assets", "check role names" kept |
| Retrieval | FAISS index of CAPEC (1 499 attack patterns), `all-mpnet-base-v2`, top-3 | same index file, read directly ([`rag.py`](../../src/mal_copilot/stages/stage1_dsl/rag.py)) |
| Compiler | `malc` 0.2.0 | `malc` 0.2.0 (optional layer, bundled in the image) **plus** mal-toolbox compiler |
| HTTP contract | `POST /generate-mal` → `{status, mal_code, compiler_status, parsed_json}` | identical contract; `status=success` whenever a language was generated, `compiler_status` = `Compilation Successful` / `Compilation Error: …`; the `api_key` form field still works (deprecated) |
| Schema helpers | `get_inlined_schema`, `remove_key_recursive`, `simplify_optional_anyof` | same names, extended to a provider-neutral schema ([`schema_utils.py`](../../src/mal_copilot/llm/schema_utils.py)) |

## 2. Problems found in the original

| # | Finding | Effect | New implementation |
|---|---|---|---|
| 1 | **Association role names are described inverted.** `end1_role_name` is described as "role name used from end1 to access end2", but the transpiler writes it next to end1 (`End1 [end1_role] … End2`). In MAL the field next to an asset is that asset's *own* role, i.e. the name the *other* end uses to reach it. | The model is instructed to produce fields on the wrong side; `reaches` via such a field fails to compile. This matches the "confused role names in associations" errors reported in the ER 2025 evaluation and explains the repeated "double check the role name" warnings in the prompt. | `left_field` / `right_field` are documented as the role of that end, with a worked example in the prompt; field names are validated by both compilers. |
| 2 | **AND steps can silently become OR steps.** The system prompt asks for `"|"`/`"&"`, the schema description for `"AND"`/`"OR"`, and the transpiler emits `&` only for the exact string `"AND"`. | An answer following the system prompt (`"&"`) is transpiled as an OR step – a semantic change that no compiler can detect. | `step_type` is an enumeration (`or`, `and`, `defense`) enforced by the schema. |
| 3 | **TTC parameters are emitted in field order, not in MAL order.** The transpiler prints every non-null parameter in declaration order (`p, n, λ, k, θ, μ, σ, x, α, σ², a, b`). | `Binomial` is emitted as `Binomial(p, n)` instead of `Binomial(n, p)`; any extra parameter filled by the model changes the arity; `TruncatedNormal` uses the variance where MAL expects the standard deviation. | Parameters are positional in MAL order; the arity is checked in the schema (`SCHEMA_VALUE_ERROR`) before compilation; ranges are checked by the compilers. |
| 4 | Distribution set incomplete | named MAL distributions (`EasyAndCertain`, …, `Enabled`, `Disabled`, `Zero`, `Infinity`) cannot be expressed; defenses cannot carry a default state; the prompt mentions a `Deterministic` distribution that is not in the schema | all MAL distributions are available |
| 5 | Compiler input in a fixed file `temp_generated.mal` in the working directory | race condition between concurrent requests | private temporary directory per call |
| 6 | No repair: a compiler error is returned to the user | the language creator must fix it manually | validator-driven repair loop (JSON-Patch or regeneration) |
| 7 | No descriptions in the generated `.mal` | the language is hard to review | every element carries `user info`, used for the glossary |
| 8 | `FAISS.load_local(..., allow_dangerous_deserialization=True)` | unpickling an index file can execute arbitrary code | restricted unpickler that only accepts the two LangChain container classes |
| 9 | API key sent from the browser in every request; Gemini model ID hard-coded | key exposure; no model comparison | server-side credentials (key field still accepted for the old frontend), configurable providers and models |

Findings 1–3 are relevant for interpreting the ER 2025 results: part of the syntax and semantic
errors of the original system can be attributed to the representation rather than to the model.

## 3. MAL semantics checked in the new implementation

* **Compiler agreement.** On 13 typical faults (duplicate assets/steps, unknown steps/fields/assets,
  invalid distributions, defenses with attack-step TTCs, inheritance cycles, multi-hop and subtype
  step expressions) mal-toolbox 2.11.0 and malc 0.2.0 reach the same verdict
  ([`tests/integration/test_compiler_agreement.py`](../../tests/integration/test_compiler_agreement.py)).
* **Reserved words.** malc rejects `C`, `I`, `A`, `E`, `let`, `include`, `abstract`, `asset`,
  `category`, `associations`, `extends`, `info` as names; mal-toolbox accepts some of them. The schema
  rejects them, so a language that passes mal-toolbox also passes malc.
* **Defense semantics.** In MAL (and in mal-simulator) an *enabled* defense blocks the AND steps it
  reaches; an OR step stays reachable through any other parent. A defense that reaches an OR step is
  therefore usually ineffective. Neither the original prompt nor the first version of this prototype
  stated this; the demo language contained four such cases. The prompt now explains the pattern
  (`& step` with the enabling step and the defense as parents) and the validator reports
  `MAL_DEFENSE_GUARDS_OR_STEP` warnings. The original's field name `reaches_if_false` ("steps that
  become reachable if the defense is *not* implemented") expressed this semantics correctly.
* **Unused associations / empty assets** are reported as warnings (malc also warns about unused
  associations).

## 4. Differences that remain deliberate

* The new schema nests assets in categories instead of referencing a category by name (no
  dangling category references).
* `reaches` is a MAL step expression string (e.g. `host.software[Database].read`) instead of a
  `{role, step}` pair: multi-hop navigation and subtype selection are possible, the allowed
  characters are restricted so that an expression cannot break the surrounding syntax.
* Defenses are attack steps with `step_type = "defense"` (MAL's own model) instead of a separate list.
