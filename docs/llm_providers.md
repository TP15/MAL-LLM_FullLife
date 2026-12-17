# LLM providers: Gemini, Claude and OpenAI

All language-model calls go through one interface,
[`LLMClient`](../src/mal_copilot/llm/base.py), with two operations:

* `generate_structured(system, prompt, schema, ctx)` – the answer must conform to a Pydantic model;
* `generate_text(system, prompt, ctx)` – free text.

`ctx` (`CallContext`) states the run, stage, *purpose* (`generation`, `retry`, `rationale`,
`glossary`, `digest`, `inventory`, `report`, …) and attempt number. It is used for the token ledger
and to locate recorded fixtures.

## 1. Design

```mermaid
classDiagram
    class LLMClient { <<protocol>> generate_structured(); generate_text() }
    class ProviderClient { <<abstract>> retries · timing · JSON parsing · Pydantic validation; _call()*; _is_transient()* }
    LLMClient <|.. ProviderClient
    ProviderClient <|-- GeminiClient
    ProviderClient <|-- AnthropicClient
    ProviderClient <|-- OpenAIClient
    LLMClient <|.. FakeLLMClient
    LLMClient <|.. LedgerLLMClient : decorator
    LLMClient <|.. RecordingLLMClient : decorator
```

A provider implements only `_call` (send one request, return text and token counts) and
`_is_transient` (which errors are worth retrying). Everything else – transport retries with
exponential backoff and jitter for HTTP 429/5xx/timeouts, latency measurement, parsing and
**re-validating** the answer with Pydantic – is shared, so the three providers behave identically
from the stages' point of view. A schema violation raises `LLMOutputError`; it is not retried at the
transport level but handed to the stage's repair loop, which feeds the diagnostics back to the model.

Decorators add cross-cutting concerns: `LedgerLLMClient` writes one ledger entry per call (also for
failures), `RecordingLLMClient` stores every answer in the fixture layout of `FakeLLMClient`.

**Images (D-037).** `generate_text` accepts optional `images` (`ImageInput`: bytes + media type;
PNG, JPEG, GIF, WEBP). Each provider places them before the prompt in the user message: Gemini as
`Part.from_bytes`, Claude as base64 `image` blocks, OpenAI as `input_image` data URLs. This is used
by one call only - turning an uploaded image into a text description (`purpose=image_description`,
model `MALC_IMAGE_MODEL`, default the main model) that the supervisor reviews. All other calls stay
text-only, and the copilots never see an image.

## 2. Structured output per provider

The Pydantic schema is converted once into a conservative, portable JSON schema
([`schema_utils.py`](../src/mal_copilot/llm/schema_utils.py)): references inlined, titles/defaults and
numeric/string limits removed (they are re-checked by Pydantic), `Optional[X]` expressed as
`type: [X, "null"]`, and `additionalProperties: false` on every object.

| Provider | SDK | Structured-output mechanism | Notes |
|---|---|---|---|
| Gemini | `google-genai` | `response_mime_type=application/json` + `response_json_schema` | Vertex AI (service account) or API key; thinking tokens counted as output |
| Claude | `anthropic` | `output_config.format = {type: json_schema, schema}` | adaptive thinking, depth via `MALC_ANTHROPIC_EFFORT`; streaming; temperature not supported by current models and therefore ignored |
| OpenAI | `openai` (Responses API) | `text.format = {type: json_schema, strict: false}` | non-strict because the portable schema has optional fields |

**Schemas too large for Claude (D-052).** Constrained decoding has a complexity limit; the historical
MAL-LLM schema exceeds it ("The compiled grammar is too large", HTTP 400). The Claude client then repeats the
call once with the schema appended to the system prompt (`SCHEMA_IN_PROMPT_INSTRUCTION`, on the Prompts page)
and remembers the schema, so later calls skip the rejected attempt. The answer is validated against the
Pydantic schema as for every provider; an invalid answer goes through the repair loop.

**Model IDs.** Defaults are in `config.DEFAULT_MODELS` (main, light). OpenAI shut down `gpt-5-mini` on
11 December 2026; the light model is now `gpt-6.1-terra`, the replacement OpenAI names.
The settings dialog also offers the newest models of each provider (`config.EXTRA_MODELS`, checked on
12 December 2026, D-056) without changing the defaults:

| Provider | Defaults (main / light) | Also selectable |
|---|---|---|
| Gemini | `gemini-3.1-pro-preview` / `gemini-3.1-flash-lite` (shutdown 7 May 2027) | `gemini-4-carbon`, `gemini-4-neon`, `gemini-4-hydrogen`, `gemini-3.8-flash`, `gemini-3.5-flash-lite` |
| Claude | `claude-opus-5-5` / `claude-sonnet-5-5` | `claude-fable-5-2`, `claude-haiku-5-5` |
| OpenAI | `gpt-5.5` / `gpt-6.1-terra` | `gpt-6.3-astra`, `gpt-6.2-sol` |

`gemini-4-argon` is not offered: since 15 December 2026 Google answers 404 for new users and names
`gemini-4-carbon` as the replacement (A-SEM uses it, D-081).
`MALC_LLM_ALLOWED_MODELS` replaces the whole list for a provider.

**Refusals (Claude).** Security content can occasionally trigger a safety classifier. With
`MALC_ANTHROPIC_REFUSAL_FALLBACK=true` (default, first-party API) the server-side fallback re-runs
a declined request on a fallback model; the model that actually answered is recorded in the
ledger. Set it to `false` for experiments that must use exactly one model.

## 3. Authentication

| Provider | Local | Google Cloud |
|---|---|---|
| Gemini (Vertex AI) | `gcloud auth application-default login`, `MALC_VERTEX_PROJECT` | attached service account with `roles/aiplatform.user` |
| Gemini (API key) | `MALC_GEMINI_USE_VERTEX=false`, `MALC_GEMINI_API_KEY` | Secret Manager → env var |
| Claude | `MALC_ANTHROPIC_API_KEY` | Secret Manager → env var (or `MALC_ANTHROPIC_USE_VERTEX=true` for Claude on Vertex AI) |
| OpenAI | `MALC_OPENAI_API_KEY` | Secret Manager → env var |

API keys are never part of a request body; the legacy `api_key` form field of `/generate-mal` is
ignored (and logged as deprecated).

## 4. Models

Each provider uses a *main* model (generation of languages, instance models, configurations,
reports) and a *cheap* model (rationale, glossary, digest, inventory). Defaults are configuration
(`DEFAULT_MODELS` in [`config.py`](../src/mal_copilot/config.py)) and can be overridden with
`MALC_MODEL_MAIN` / `MALC_MODEL_CHEAP`. Model catalogues change quickly: **check and pin the exact
model IDs before every experiment** and report them in the paper (the ledger stores the model ID
returned by the provider for every call).

## 5. Reproducibility

LLM outputs are not deterministic across calls. Reproducibility is achieved by recording:

```bash
MALC_RECORD_FIXTURES_DIR=cases/my-case/fixtures uv run mal-copilot e2e --case cases/my-case --llm anthropic
uv run mal-copilot e2e --case cases/my-case --llm fake        # exact offline replay
```

Fixtures are stored as `<stage>/<purpose>/<attempt>.json`. The replay reproduces every downstream
artifact byte for byte because all non-LLM steps (transpiler, validators, simulation with seed,
metrics, rendering) are deterministic.

## 5a. Prompt transparency (D-050)

Every call of a run is stored as one JSON blob and linked from its token-ledger entry: system prompt, prompt,
the response schema as sent, image types and sizes (never the bytes), the raw answer or the error. Open it
in the UI (context panel → Tokens → View) or with `GET /v1/runs/{run_id}/ledger/{index}/call`. Judge calls of
the evaluation: Judges tab, `GET /v1/eval/experiments/{id}/judge-calls[/{sha256}]`. All templates:
Prompts page, `GET /v1/prompts` (read from the code and `eval/prompts`, so they cannot drift).
`MALC_RECORD_PROMPTS=false` switches the recording off.

## 6. Adding a provider

Subclass `ProviderClient`, implement `_call` and `_is_transient`, add a branch in
[`llm/factory.py`](../src/mal_copilot/llm/factory.py) and default model IDs in `config.py`. No stage
code changes.
