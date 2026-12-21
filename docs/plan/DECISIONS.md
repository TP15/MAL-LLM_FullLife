# Decision log (ADR-style)

Status: **ACCEPTED** = build on it · **PROPOSED** = default, owner may still change it · **OPEN** = stop and ask
before implementing anything that depends on it.
Add new entries at the bottom. Never rewrite an accepted entry; supersede it with a new one.

---

### D-001 Gates use the existing formal validators plus human approval — ACCEPTED
Every stage boundary requires (a) a passing `ValidationResult` from that stage's deterministic validator and
(b) a recorded human approval. No additional validator types are introduced for now.
- Stage 1: `malc` compile (after Pydantic structural validation)
- Stage 2: conformance checker against the stage-1 language
- Stage 3: sim-config reference validator against the stage-2 instance model and the stage-1 language

### D-002 Decision invalidation does not cascade — ACCEPTED
A gate override invalidates exactly the decisions the human names. Dependent decisions stay active.
Revisit only if the evaluation (WP7, E2) shows stale context leaking through.

### D-003 Configurable caps — ACCEPTED
All `max_length` limits (digest, rationale, glossary, ...) are settings with defaults, not constants.
Initial defaults are in the WP2 spec.

### D-004 Storage: Cloud SQL for PostgreSQL + Cloud Storage — SUPERSEDED by D-015
- LCO metadata (runs, decisions, gate events, ledger, ...) in PostgreSQL (JSONB where useful). The same database
  later hosts the LangGraph checkpointer (WP6), so there is one stateful service.
- Artifact content in a versioned Cloud Storage bucket, content-addressed: `runs/{run_id}/{stage}/{sha256}.{ext}`.
- Both behind interfaces (`LCORepository`, `BlobStore`) with in-memory / local-filesystem implementations for
  tests. Switching to Firestore later means one new repository class.

### D-005 LLM access via Vertex AI with a service account — EXTENDED by D-016
Server-side credentials only (attached service account on Cloud Run, ADC locally). No API keys in requests.
The legacy endpoint keeps its `api_key` form field until the frontend migrates (deprecated, see WP3).
Verify the currently recommended Python SDK (the legacy code uses `google.generativeai`; check whether the
`google-genai` SDK should replace it) and which model IDs are available in which Vertex AI location.

### D-006 Region europe-west1 — ACCEPTED
All resources in `europe-west1` (frontend already runs there; GDPR for the expert study). Exception allowed only
for Vertex AI model endpoints that are not offered there — record it if it happens.

### D-007 Instance-model format = mal-toolbox model format — ACCEPTED
Stage 2 emits models loadable by the pinned mal-toolbox version so that attack-graph generation and the simulator
work unchanged. The exact file layout is documented in `docs/notes/maltoolbox_format.md` (WP4 M1).

### D-008 Retry strategy for validator failures is configurable — PROPOSED
Default `patch`: on a validator failure the copilot returns a JSON-Patch (RFC 6902 subset: add/remove/replace)
against the last attempt, applied deterministically, then re-validated. After 2 failed patch applications fall
back to `full` regeneration. `full` is selectable via config so WP7 can ablate it.
Rationale: implements the "delta encoding" idea of WP3 and saves input and output tokens.

### D-009 Rationale capture is a separate LLM call — PROPOSED
Initial stage generation keeps the proven single-purpose prompt (regression-neutral). Design decisions, open
questions and glossary text are extracted in a second, cheaper call. `affected_elements` are always computed
deterministically from artifact diffs, never taken from the LLM.

### D-010 Monte Carlo method for stage 3 — PROPOSED (decided in WP5 M1: own engine, see below; semantics replaced by D-059)
Use mal-simulator if the pinned version supports TTC sampling with seeds and repeated runs. Otherwise implement
TTC sampling + earliest-compromise propagation over the mal-toolbox attack graph (OR = min, AND = max over
parents, plus sampled TTC). Record which one and why; it must be described in the paper.
**Decision:** own engine on the mal-toolbox attack graph (`stages/stage3_sim/engine.py`). The semantics fit on
one page and can be stated exactly in the paper, seeds and common random numbers are guaranteed by construction,
and the engine does not depend on the fast-moving mal-simulator API. Full description and validation against
analytic results: `docs/notes/simulation_engine.md`.

### D-011 Stage 3 compares defense variants with common random numbers — PROPOSED
"How does defense X change time-to-compromise?" is answered by simulating config variants with identical seeds,
so differences come from the variant, not from sampling noise.

### D-012 Synchronous Python API for WP2–WP5 — PROPOSED
LLM client, repository and protocol are synchronous. Async execution comes in WP6 by running stage steps in
workers/threads. Keeps WP2–WP5 simple and testable; the interfaces stay small enough to wrap later.

### D-013 Configurable caps are checked at write time, not by schema validation — ACCEPTED
Schemas carry generous static limits only. Configurable caps (D-003) are enforced when writing to the repository
and by LLM-facing callers before writing. Historic runs therefore stay loadable after caps change.

### D-014 Tier 1 includes all active upstream decisions; digests highlight key ones — PROPOSED
The assembler includes every active decision of approved upstream stages (filtered by focus elements when
given). The digest's `key_decision_ids` only control ordering and emphasis. The LLM can therefore not hide a
decision from downstream stages by leaving it out of a digest.

### D-015 Simple persistence: one JSON document per run + content-addressed blobs — PROPOSED
Owner request: keep Google Cloud simple. Instead of Cloud SQL (D-004), each run is stored as one JSON document
(`runs/{run_id}/lco.json`) in a `DocumentStore` (memory / local disk / Cloud Storage); artifact contents stay in
content-addressed blobs (`runs/{run_id}/{stage}/{sha256}.{ext}`). Writes use an optimistic-concurrency token
(GCS object generation) and an in-process per-run lock; Cloud Run runs with `--max-instances 1`. The repository API
(`LCORepository`) is unchanged and still append-only, so a database-backed implementation can be added later
without touching the stages. Consequences: no Alembic migrations, no Postgres triggers (WP2 M7 replaced).

### D-016 Provider-neutral LLM layer: Gemini, Claude and OpenAI — PROPOSED
Owner request: run the pipeline with Gemini, Claude or ChatGPT. `LLMClient` has one implementation per provider
(`google-genai`, `anthropic`, `openai`), selected by `MALC_LLM_PROVIDER`; shared retry/validation logic lives in
`ProviderClient`. Gemini keeps D-005 (Vertex AI + service account); Claude and OpenAI use API keys from Secret
Manager (or Claude on Vertex AI). The ledger records provider and the model ID returned by the provider.
Default model IDs are configuration (`DEFAULT_MODELS`) and must be verified before experiments.

### D-017 Stage-1 validator: mal-toolbox compiler, reference malc optional — PROPOSED
The stage-1 gate uses (1) a tree-sitter syntax check, (2) the mal-toolbox compiler/analyser and (3) language-graph
construction; the reference `malc` binary runs additionally when `MALC_MALC_PATH` is set. Rationale: the same
library builds the attack graph in stage 3, so every approved language is usable downstream; no Java/binary is
needed on Cloud Run. See `docs/notes/mal_validator.md`.

### D-018 Legacy MAL-LLM code not in the repository: re-implementation — PROPOSED (affects paper claims)
`deployment_folder/main.py` (legacy MAL-LLM) was not part of this repository. Schema (`MALModel`), transpiler,
prompts and schema helpers were re-implemented from the ER 2025 paper; golden tests therefore compare against the
re-implementation, not against legacy output (WP3 M1/M2 adapted). The legacy HTTP contract `POST /generate-mal`
(`{status, mal_code, compiler_status, parsed_json}`) is provided by the new API. If the legacy code is added later,
its golden outputs should be compared with `json_to_mal`.

### D-019 Glossary definitions are taken from the artifact where possible — PROPOSED
The stage-1 schema already requires a description for every element (emitted as MAL `user info`). The glossary uses
these descriptions deterministically; only elements without description are defined by the cheap model, whose
answer must contain exactly the requested keys (WP3 M6). Stage-2 glossary entries are generated in code.

### D-020 Derived stage-3 artifacts after the gate — PROPOSED
The stage-3 gate approves the configuration *before* execution (WP5 M7). `sim_results`, `metrics` and
`analyst_report` are computed from the approved configuration and may be registered while the stage is `approved`
(`DERIVED_KINDS`); the stage status does not change. All other artifacts remain locked (`STAGE_LOCKED`).

### D-021 Stage-2 links are field-based — PROPOSED
Instance links are expressed as `source_id --field--> target_id` (field = association field of the source type),
exactly as mal-toolbox stores associations. This is unambiguous even when a language reuses an association name
(as the MAL example language does for `Credentials`). The conformance checker counts multiplicities over both ends.

### D-022 Critical paths and decision linking — PROPOSED
The engine records, per reached target, the predecessor that determined the earliest compromise time (for AND steps
the latest parent). Linking collects instance steps, instance assets, concrete asset types, the *declaring* language
step and crossed associations along that path, and matches active decisions with the prefix rule. Ancestor types
are not added (they would link every decision about a parent type to every path).

### D-023 Gaps of the instance model become open questions for stage 3 — PROPOSED
Each component that stage 2 cannot represent is recorded as an `OpenQuestion` targeted at the simulation stage, so
the analyst report states which parts of the system are not covered by the results.

### D-018 update (October 2026): legacy code now available — PROPOSED
The original backend and frontend were added under `MAL-LLM Backend/` and `MAL-LLM Frontend/`. The stage-1
re-implementation is kept (it fixes three representation problems of the original, see
`docs/notes/legacy_comparison.md`); the legacy contract of `/generate-mal` now mirrors the original exactly
(`status=success` whenever a language was generated, compiler verdict in `compiler_status`, `api_key` still
accepted per request). The original CAPEC index is used unchanged.

### D-017 update (October 2026): reference malc bundled — PROPOSED
`malc` 0.2.0 from the original backend is copied into the container image and enabled via `MALC_MALC_PATH`, so the
stage-1 gate requires both mal-toolbox and malc to accept a language (as in the original system). The agreement of
both compilers is tested in CI.

### D-024 MAL modelling lint (warnings) — PROPOSED
After compilation the validator reports MAL modelling problems as warnings: defenses reaching OR steps (ineffective
under MAL semantics), unused associations, concrete assets without steps. Warnings do not fail the gate (the
language is valid MAL) but are shown to the human reviewer; the prompt states the corresponding rules.

### D-025 Schema hardening of the stage-1 representation — PROPOSED
Identifiers must be MAL identifiers and must not be words reserved by malc; step expressions may only contain
characters of MAL step expressions; TTC distributions must have the right number of parameters. These checks run
before compilation and feed `SCHEMA_*` diagnostics into the repair loop.

### D-026 mal-toolbox analyses are advisory, not a gate — PROPOSED
WP4b adds deterministic analyses on the mal-toolbox attack graph (reachability, defense impact, what-if association
cuts, paths). They are available on demand (CLI, API) and in the e2e outputs, but they are neither part of a gate
nor of the assembled context. Making them a gate condition or Tier 0/1 context changes the protocol the paper
describes and needs the owner's decision (WP4b *Stop and ask*).

### D-028 External instance models are validated before mal-toolbox loads them — PROPOSED
mal-toolbox 2.11.0 silently accepts abstract types, unknown defenses, duplicate names (renamed) and language
mismatches, does not check lower multiplicities, and aborts at the first other fault with a bare `KeyError`
(`docs/notes/maltoolbox_api.md`). `ToolboxModelChecker` therefore checks the raw model file completely, with stable
`TBX_*` codes, and builds the toolbox `Model`/`AttackGraph` only when no error was found. The stage-2 conformance
checker (WP4) stays the stage-2 validator; the new checker serves models that do not come from the copilot.

### D-027 Qualitative reachability semantics — PROPOSED (the engine follows the same rules since D-059)
The WP4b analyses decide reachability as the least fixpoint of the MAL rules: entry points are reached; an OR step
needs one reached attack-step parent; an AND step needs all its attack-step parents and every condition parent to
hold (defense not enabled, `E` requirement met, `!E` requirement not met). Conditions never block OR steps. TTCs are
ignored. Entry points are an assumption ("the attacker already holds this step") and are reached unconditionally,
even if a condition guards them; an AND step without attack-step parents is reachable only as an entry point. A defense counts as enabled only with probability 1; uncertain defenses are treated as disabled (worst case
for the defender) and listed. This deliberately differs from the Monte Carlo engine in three places – OR steps with an enabled defense
parent, guarded entry points, existence steps (`docs/notes/analysis.md` §2) – which stays unchanged until the owner
provides the simulation context.

### D-029 Per-request LLM selection from the web UI — ACCEPTED (owner, October 2026: keys may be stored in the browser)
The UI sends provider, main model, light model and API key in the headers `X-LLM-Provider`, `X-LLM-Model`,
`X-LLM-Light-Model`, `X-LLM-Api-Key` (UI spec §10). The server checks provider and models against an allow-list
(`MALC_LLM_ALLOWED_MODELS`, default: the two default models per provider), builds the copilots for that request
only, never stores or logs the key (it is redacted from error messages; fixture recording is disabled for client
keys) and records provider and model in the token ledger. Without the headers the server-side credentials apply
(D-005). `MALC_CLIENT_LLM_SELECTION=false` disables the mechanism. Keys are kept in the browser's
`localStorage` by default (as in the original frontend); the settings dialog offers session-only storage.

### D-030 One container serves API and web UI — PROPOSED
The built UI (`frontend/dist`) is served by the FastAPI application (`MALC_FRONTEND_DIST`) from the same Cloud Run
service: one deployment, one URL, no CORS configuration, and API keys never cross origins. Client-side routes fall
back to `index.html`; API paths (`/v1`, `/health`, `/generate-mal`, `/docs`) are never shadowed.

### D-031 Optional run name — PROPOSED
`LifecycleContext.name` (optional, set at creation) is a display name for the runs list. It is metadata only and
never part of an assembled context; the immutable user intent stays the only description of the task.
`RunSummary` additionally reports total tokens and the time of the last activity.

### D-032 Browser access through Identity-Aware Proxy (organizations) — PROPOSED, default changed by D-033
The Cloud Run service (API + web UI) is deployed with `--no-allow-unauthenticated --iap`: users sign in with their
Google account and need `roles/iap.httpsResourceAccessor`; the IAP service agent gets `roles/run.invoker`. A public
deployment is possible (`ACCESS=public`) but not recommended, because every visitor could use the server-side model
credentials and read all runs. The prototype keeps `--max-instances 1` and the synchronous API (D-012, D-015).

### D-033 Access code for a public deployment — PROPOSED
IAP admits identities of a Google Cloud organization by default; the owner has a private Google account. The default
deployment is therefore publicly reachable and protected by an access code (`MALC_ACCESS_TOKEN`, a long random value
in Secret Manager). All API paths require it - the UI exchanges it once for an HttpOnly, SameSite=Strict session
cookie holding an HMAC of the code (30 days), scripts send `X-Access-Token` or `Authorization: Bearer`. `/health` and
the static UI files stay open; comparisons are constant-time and failed sign-ins are delayed. It is one shared code,
not a user management: suitable for a small research team, not for a public service. IAP (D-032) remains available
for projects inside an organization.

### D-034 The supervisor answers open questions — PROPOSED
Copilots raise open questions (D-009); the protocol allows `open → resolved` but nothing could resolve them.
The supervisor now answers a question in the UI (gate panel, stage extras, LCO panel) or via
`POST /v1/runs/{id}/questions/{qid}/answer` (`actor`, `resolution`). A question is answered once (`QUESTION_RESOLVED`
otherwise); the answer is capped (`MALC_CAP_RESOLUTION`, 1000) and stored with `resolved_by` and `resolved_at`.
Answering is a human input, not a gate: it calls no LLM, changes no stage status and starts no stage. The answer
reaches the copilot of the target stage as a Tier 1 section `answered_questions`; a digest may hand on answered
questions (rendered as "Answered: …" instead of "Open: …"), so an answer given before approval no longer makes the
digest fail. Changing an existing artifact because of an answer remains a Refine or a human edit.

### D-035 Inventory quotes are located tolerantly and replaced by the description's text — PROPOSED
The stage-2 inventory anchors every component with a `source_quote` from the system description. The exact
substring check (whitespace only) rejected nearly all quotes of real descriptions: models change typographic quotes
and dashes, drop Markdown markup, change case, shorten with "..." or alter single words, and stage 2 failed after
the retry. The check now locates a quote deterministically (`stages/stage2_instance/quotes.py`): substring after
normalisation (NFKC, quotes/dashes unified, markup removed, whitespace collapsed, case folded), ellipsis fragments
(>= 4 characters) in order, or the most similar window with a similarity of at least
`MALC_INVENTORY_QUOTE_MIN_SIMILARITY` (0.85; 1.0 = normalised matches only). A located quote is **replaced by the
description's own span** (widened to whole words), so every stored quote still occurs verbatim in the user's text
and the model's wording is never trusted. Translated or invented quotes are still rejected. The prompt now asks
explicitly for a character-by-character copy in the description's language.

### D-036 The container image does not fall back to Vertex AI — PROPOSED
`gemini_use_vertex` defaults to `true` (D-005), so a console deployment without `MALC_GEMINI_USE_VERTEX=false`
reported server credentials for Gemini: the UI then sent requests without the user's key, and they failed with
`403 SERVICE_DISABLED` because the Vertex AI API was not enabled. The image now sets `MALC_GEMINI_USE_VERTEX=false`;
`deploy/deploy.sh`, which enables the API and grants the role, sets it to `true` explicitly. Local runs keep the
default of `config.py`. A provider error naming the disabled Vertex AI API is reported as `VERTEX_AI_DISABLED` with
the fix in the message.

### D-037 Images become reviewed text before any copilot sees them — PROPOSED
Supervisors want to upload network diagrams, whiteboard photos and screenshots (PNG, JPEG, GIF, WEBP). Passing images
into every copilot call was rejected: every provider, the context assembler (text tiers), the repair loops and the
verbatim provenance check of the stage-2 inventory would change, and each retry would resend the image. Instead an
image is turned into text **once** by a vision-capable model (`LLMClient.generate_text(images=...)`, purpose
`image_description`, model `MALC_IMAGE_MODEL`, default the main model, recorded in the token ledger) and the
supervisor reviews that text: in stage 2/3 it is inserted, marked, into the editable input; in stage 1 it is shown next
to the image attachment and can be corrected - a correction is a new `ImageDescription` (`created_by=human`) that
supersedes the model's text (append-only). Copilots only ever see the current text. Deterministic checks: file type
from the magic bytes, size `MALC_IMAGE_MAX_BYTES` (10 MB), description non-empty and within
`MALC_CAP_IMAGE_DESCRIPTION` (8000 characters, one retry). The same image in the same stage is not described twice.
The LCO gains `image_descriptions` (image blob reference + sha256, text, model, actor, supersedes). The description is
an LLM output that enters the pipeline as reviewed input; the evaluation should report when a case used images.

### D-038 The stage-1 language gets its own, larger output-token budget — PROPOSED
The size of a generated language grows with the number of assets and attack steps in the scenario, but every call
shared one budget (`MALC_LLM_MAX_OUTPUT_TOKENS`, 32000). On Gemini thinking tokens count against that budget, and a
truncated answer is not parseable JSON: the repair loop then regenerates with the same budget and fails again. Nothing
else caps the language (the portable schema drops `maxItems`, the prompt asks for complete attack paths). The
generation, repair (patch and full) and refinement calls of stage 1 now use `MALC_LLM_MAX_OUTPUT_TOKENS_LANGUAGE`
(default 65536, the maximum output of Gemini 3.1 Pro); all other calls keep the default budget. The budget travels in
`CallContext.max_output_tokens`, so the `LLMClient` protocol, the fake client and the fixtures are unchanged. The
budget is an upper bound and does not change what the model generates for small scenarios.
A truncated answer is now detected from the provider's stop reason (Gemini `MAX_TOKENS`, Claude `max_tokens`, OpenAI
`incomplete`/`max_output_tokens`) and raised as `LLMOutputTruncated`; the repair loop reports the diagnostic
`LLM_OUTPUT_TRUNCATED` (naming the setting to raise) and stops instead of regenerating with the same budget. The
stage-1 system prompt gains rule 10: the size of the language follows the source, every named asset, attack step and
defense is modelled and none is merged or left out to keep the language short. This is a prompt change; generations
before and after it are not directly comparable in the evaluation.

### D-039 Going back retires the work of later stages; gap questions follow the instance model — ACCEPTED (owner, November 2026)
Supervisors reported that after extending the language because of stage-2 gaps, the old questions were still there
although the new assets covered them. Reopening (or overriding) a stage only marked later stages `stale`: their
decisions stayed active (and reached the regenerated stage as Tier 1 context), their open questions stayed open (and
were shown at every gate), and their glossary stayed. Going back to a stage (`override`, `reopen`, `send_back`) now
retires the work of every later stage that has started: its **active decisions and open questions become
`superseded`** (new status, distinct from `invalidated`, which stays reserved for the decisions a human rejects at an
override, D-002), its glossary is cleared, and the gate event lists the superseded IDs. What is *not* removed, and why:
artifacts, digests and gate events (append-only audit trail; a stale stage keeps showing its last version); answered
questions (human input - kept until the next version of their stage shows their subject is gone); decisions and
questions of the reopened stage and of earlier stages (still describe valid work; the override names what is wrong).
Superseded decisions and questions never appear in assembled context or digests (`DIGEST_QUESTION_SUPERSEDED`) and
cannot be answered (`QUESTION_SUPERSEDED`). Stage 2 also synchronises its gap questions with each passing version
(generate, refine, manual edit): every open gap has exactly one question keyed `about = gap:<component>`; a question
whose gap was closed is superseded by the new instance model - also an answered one, since its answer is about a
component that is now modelled; legacy gap questions without a key are re-raised with one. New invariant 5: every
superseded decision is referenced by exactly one gate event. This narrows D-002 only for decisions of *later*
stages that depend on the reopened artifact by construction; evaluation E2 should report it (it removes a source of
stale context that the non-cascading override left in place). It extends the protocol described in the paper.

### D-040 Gaps of stage 2 can be sent back to gate 1 — ACCEPTED (owner, November 2026)
Instead of adding missing asset types by hand, the supervisor sends the gaps (and, optionally, the validator errors
of the instance model and a note) back to gate 1. The findings are built deterministically from the stored gap
report and inventory (component name, description, verbatim quote, reason, closest type) into a `ChangeRequest`,
stored as a `change_request` artifact of stage 1, and referenced by a new gate event `send_back`
(`source_stage = instance`). Stage 1 is reopened (D-039 retires the stage-2/3 work) and the stage-1 copilot refines
the language with an instruction rendered by code from the request (`POST /dsl/apply-change-request`, a separate,
retryable request; the UI starts it right after sending). The copilot never approves: the extended language must
pass malc/mal-toolbox and gate 1 again, and stage 2 is regenerated by the supervisor. During any stage-1 refinement
the copilot may propose answers to open questions raised in or addressed to stage 1 (`answered_questions`); only
offered IDs are stored, as `proposed_resolution` on the still-open question, and the supervisor takes a proposal over
(or not) - copilots never resolve questions. Endpoints: `GET/POST /v1/runs/{id}/instance/send-back`; CLI
`gate send-back`.

### D-041 Branch runs — ACCEPTED (owner, November 2026)
Going back in place changes the run, so the earlier result is no longer available for reuse or comparison. Reopen
and send-back can therefore create a **branch run** instead (`POST /v1/runs/{id}/branches`, `branch: true` on
send-back, CLI `--branch`): a new run with the same user intent that copies the reopened stage and all earlier stages
(artifacts with their blobs, decisions, questions raised there, glossary, digests, image descriptions and gate events,
all with their IDs and timestamps, so invariants 1-5 hold in the branch) and starts the later stages fresh
(`not_started`). The parent run is only read. The branch records `forked_from` (parent run, stage, actor, reason); the
runs list shows it. The token ledger is not copied, so every token is counted once, in the run that spent it - the
cost of a branch's result is the sum over the lineage. The UI copies the remembered stage-2/3 inputs of the browser to
the branch. A branch is a normal run: it can be exported or branched again.

### D-042 An existing MAL language can be the base of stage 1 (GitHub link, inheritance) — PROPOSED
Users want to build on published languages (e.g. `mal-lang/coreLang`, `mal-lang/CadsLang`) instead of letting the
copilot regenerate generic assets. A run can now name a **base language** by its GitHub link (repository, folder,
`.mal` file or raw link; `POST /v1/runs` field `base_language_url`, CLI `--base-language`, UI field "Base language").
*Import* (deterministic, once per run, before any LLM call): resolve the ref (default branch) and, if the GitHub API
is reachable, the commit; find the entry file (`main.mal`, `src/main/mal/main.mal`, or the only `main.mal` in the
tree); follow `include`s with the tree-sitter MAL parser (commented-out includes are ignored, paths outside the
repository rejected); **flatten** (each file inlined once with a `// --- file:` comment, defines removed); compile
with the stage-1 compiler - a base that does not compile is rejected. Only GitHub hosts are contacted; limits
`MALC_BASE_LANGUAGE_MAX_FILES` / `_MAX_BYTES` / `_TIMEOUT_S`; optional `MALC_GITHUB_TOKEN`. The LCO records the
reference in the immutable `UserIntent.base_language` (link, repository, ref, commit, entry file, defines, every
fetched file and the flattened base as blob references + sha256); exports include these blobs.
*Generation:* the copilot's `mal.json` holds only the **extension** - new assets that `extends` base assets,
re-declared inherited steps with `append_reaches` (`+>`, new schema field, default `false`), new associations. The
system prompt gains rules B1-B6 (never redefine base elements, reuse them, extend the most specific base asset) and
a deterministic summary of what each base asset declares (capped by `MALC_BASE_LANGUAGE_PROMPT_MAX_CHARS`).
*Artifact:* every `mal_source` version is ONE self-contained file - the generated extension first (its `#id`), then
the flattened base after the marker line `// ===== BASE LANGUAGE`. Alternatives rejected: keeping `include`
statements would require every consumer (stage 2/3, handoff zip, malc, mal-toolbox, the simulation job) to resolve
includes against stored files; putting the base first would shift every line number the repair loop sees. MAL
resolves names after parsing, so the order does not matter to the compilers.
*Validation:* errors are always reported (e.g. a redefined base asset). Warnings that belong to the base (lint on base
assets/associations, malc warnings in the base section) are replaced by one `BASE_LANGUAGE_WARNINGS` info - they
cannot be fixed in the extension. If malc fails only inside the base while mal-toolbox compiled the language (CadsLang
uses `@hidden` tags and `effect` steps, which malc 0.2.0 cannot parse), the result carries
`MALC_BINARY_BASE_UNSUPPORTED` (info) and the language counts as checked by mal-toolbox only.
*Downstream:* base elements are elements of the approved stage-1 artifact, so stage 2/3 may use them (the "only
upstream elements" rule is unchanged). Decisions may reference base elements. The glossary takes base asset types
with their own `user info` (no LLM call); the base's steps are not re-described. Tier 0 shows the extension verbatim
and the base as a one-line-per-asset summary (coreLang: ~12k instead of ~114k characters).
Evaluation: runs with a base language are a separate condition (different prompt and artifact size).

### D-043 LLM judges for the evaluation — ACCEPTED (WP7)
Judged scores (requirements of case R, ExPerT of the MITRE techniques) come from three LLM judges, one per
provider family (Gemini, Claude, OpenAI), never from humans. Each judged scorer runs with every judge; records are
stored per (generator, judge). The headline value is the mean of the judges of the *other* families; the
self-judged value is stored separately and the difference is reported as homologous bias (named as a threat in
ER 2025). Agreement: Krippendorff's alpha per decision type (nominal for present / matched, ordinal for the
LOW/MEDIUM/HIGH levels); decisions without a strict majority are `uncertain` and counted. Judges run at
temperature 0 (`MALC_EVAL_JUDGE_TEMPERATURE`, `None` for models that reject a temperature); every raw answer is a
content-addressed blob indexed by sha256(model, temperature, system, prompt, schema), so scores can be recomputed
offline without calls (NFR-2). Judge claims are checked: a requirement verdict needs an evidence quote that occurs
in the language (otherwise the answer is invalid and counted); ExPerT counts and metrics are computed by code from
the pair IDs (`matched` = valid pairs, `reference_only` / `generated_only` = aspects in no valid pair; the judge's
own unmatched lists are kept as `*_reported`). The ExPerT prompts 3a–3d are used verbatim; only a structured-output
schema is added (the 3a aspect list is wrapped as `{"aspects": [...]}` because providers need an object at the
root) plus a one-line system prompt. 3c/3d run per matched pair (FR-22) or once over all matched evidence
(`MALC_EVAL_EXPERT_ALIGNMENT=combined`, as the ER 2025 results were produced; 2 instead of 2 × pairs calls).
Requirements: `lenient` = the judge's verdict; `strict` additionally needs a `strict_names` entry of the catalogue
as identifier or in the quote (REQ-15: `AuthData`). Offline judges `fake-a/b/c` (three slightly different string
rules) exist for tests and the offline demo only; their scores mean nothing.

### D-044 Historical MAL-LLM baseline as prompt only — ACCEPTED (WP7)
The baseline for new runs is the MAL-LLM process of ER 2025 reduced to what it was: one LLM call with the legacy
system prompt and Pydantic schema (verbatim from the ER 2025 notebook, identical to
`MAL-LLM Backend/deployment_folder/main.py`; `eval/baselines/mal_llm_2025/`), no retrieval, no compiler loop, no
rationale. It replaces the Base-LLM of ER 2025 as baseline for new runs; the ER 2025 rows stay as published
reference rows. The transpiler is the notebook's `json_to_mal` with one change: the association line of the
backend (`end1_role` next to `end1`). Only this combination reproduces the stored ER 2025 MAL-LLM output byte for
byte (the notebook alone swaps association roles; the backend alone breaks TTC and step types), checked by a unit
test on the stored answer. The result is stored as `mal_source` only (the legacy JSON does not fit the copilot
schema) and validated by the same independent validator; evaluation runs never pass a gate on the LLM's word.
Finding: the ER 2025 MAL-LLM output fails the mal-toolbox check (`MALC_SEMANTIC`, inverted roles of one
association) although ER 2025 reports 0 syntax errors; table A shows the published value as reference row and the
recomputed one next to it. Open risk (M4 stop-and-ask item): the legacy schema has non-ASCII property names
(`λ`, `μ`, `σ`, `σ²`); whether Claude and OpenAI structured outputs accept it unchanged can only be checked with
real calls (M10).

### D-045 Context mode for ablation — ACCEPTED (WP7)
`MALC_CONTEXT_MODE` / `LifecycleContext.context_mode`: `full` (default, all sections), `artifact_only` (Tier 0 +
task only), `no_decisions` (drops only the design decisions). Selectable for evaluation runs only; normal runs stay
`full` (the demo regression is byte-identical). The mode is stored in the LCO, copied by branching and written to
the ledger CSV, so every number can be traced to the context it was produced with.

### D-046 No human participants in the evaluation — ACCEPTED (owner, December 2026)
The quantitative evaluation of ER 2025 compared MAL-LLM with six human participants (P1–P6). The new evaluation
(WP7) does not repeat or reuse that comparison: it compares the historical MAL-LLM process (D-044) with the new
copilots under the same setup, and the reference cases (the CTI cases and their reference languages) are the
gold standard. Consequently no participant output, score or time is stored in `eval/cases`, table A has only the
LLM rows of ER 2025 (Base-LLM, MAL-LLM), and no pseudonymisation mapping exists. WP7 FR-2, FR-30 and NFR-6 were
changed accordingly.

### D-047 Reference artefacts of L2 and L3 drafted by Claude, reviewed by the owner — ACCEPTED (owner, December 2026)
The reference language, instance model, simulation config and metrics of the lifecycle cases L2 and L3 are
written by Claude and became gold standard with the owner's review (approved December 2026, together with the
probes of L1–L3, which are frozen since). To keep the review small and the numbers trustworthy, only `language.mal`, `instance_spec.json` (stage-2
copilot schema) and `sim_config.json` are hand-written; `instance_model.json` and `metrics.json` are generated by
`eval/tools/build_lifecycle_references.py`, which first runs the gate validators (stage-1 validator, conformance
checker, sim-config validator). A unit test keeps all lifecycle references valid and their metrics reproducible.
Risk for the paper: references and copilot outputs come from the same model family, so table C should state who
wrote and who reviewed the references.

### D-048 Liveness of evaluation workers and an activity log — ACCEPTED (owner feedback, December 2026)
Experiments run in a worker thread of the API process. Cloud Run with request-based CPU starves that thread
between requests, and a restart or a new revision kills it; the stored status then stayed `running` forever and
the UI polled forever ("endless loop"). Decision: (1) a running experiment records the worker (host, pid, random
id) and a heartbeat that every step refreshes; reading an experiment whose worker is gone (same process but no
`run()` executing, or another process with a heartbeat older than `MALC_EVAL_STALE_AFTER_S`, default 600 s) or an earlier process on the same host (a restarted
server)
marks it `interrupted`, resets running units to `pending` and keeps finished ones, so Start resumes it
(idempotent units, FR-17). (2) Units store their current step and start/end time; the experiment keeps a capped
activity log (`MALC_EVAL_LOG_MAX`, default 1000 lines) with the steps of each unit, one line before and after
every model call (purpose, attempt, tokens, latency; never prompts, answers or keys) and the scoring progress.
(3) The Cloud Run service is deployed with `--no-cpu-throttling` (instance-based billing). A durable job queue
(Cloud Tasks / Cloud Run Jobs) would remove the dependency on one instance but is out of scope for the prototype.


### D-049 Projects group runs and their branches — ACCEPTED (owner feedback, December 2026)
Runs were one flat list, so branches and the runs of one study were hard to keep together. Decision: a project is
one JSON document `projects/<id>.json` in the key-value store of the repository (same backends as the
evaluation store: memory, local directory, GCS; D-015, no database). A run stores an optional `project_id` in its
LCO and `RunSummary`; a branch inherits the project of its parent, so all branches of a run stay in one place.
The project is organisational metadata only: it never enters assembled context (Tier 0/1/2) and never affects a
gate. A run can be moved between projects; a project can only be deleted while it holds no runs. Every
evaluation experiment gets its own project `eval-<experiment id>` (kind `evaluation`), so its many runs do not
crowd the user's projects. Runs created before this change have no project and are listed under
"Without project".

### D-050 Prompt transparency: every model call is stored, every prompt is listed — ACCEPTED (owner, December 2026)
The owner asked to see the prompts and system prompts everywhere. Decision: (1) the token-ledger decorator
stores every call of a run as one content-addressed JSON blob (system prompt, prompt, provider-portable response
schema, media type and size of images, raw answer or error, provider, model, purpose, attempt, temperature) and
links it from the `TokenLedgerEntry` (`call_blob_uri`, `call_sha256`; references + sha256 only, D-015). Image
bytes and API keys are never part of a record. Evaluation generator calls go through the same decorator;
judge calls store the same record and link it from the score record's `raw_answers`. (2) `GET /v1/prompts`
lists every system prompt and prompt template by reading the constants and prompt files themselves (no copy that
could drift); inline prompts of the glossary, the rationale draft and the repair loop became named constants
with unchanged text. (3) The UI shows a call from the ledger ("View") and the Judges tab, and the catalogue on a
Prompts page. Recording is on by default and can be switched off with `MALC_RECORD_PROMPTS=false`. Cost: one
blob per call (prompts are typically 5–30 kB). Prompts contain the user's own case material, which already
lives in the same blob store.

### D-051 Reference models of the lifecycle cases can be opened as runs — ACCEPTED (owner, December 2026)
"Open as run" in the Cases tab creates an ordinary run from the reference of L1–L3 (project "Reference models"):
the reference language (converted to the copilot schema by the mal-toolbox compiler), the instance model and
the simulation config are submitted as human edits of the supervisor who clicks, each with a rationale that
names the reference file; each is checked by its gate validator and the gate is approved in that supervisor's
name only if it passed (Validated Handoff Protocol unchanged); then the simulation runs. The approvals write the
StageDigests with the configured model (offline: `eval/fixtures/reference_run`). The report is left to the
supervisor. Cases R and T1–T5 have only a reference language and are not offered. Purpose: compare a copilot
run with the reference in the same workspace and branch from the reference.

### D-052 Claude: schema in the prompt when a response schema is too large; OpenAI light model updated — ACCEPTED (owner feedback, December 2026)
On the first real Q1 pilot the Claude API rejected a response schema with HTTP 400 "The compiled grammar is too
large" (constrained decoding has a complexity limit that the API does not publish), and OpenAI had shut down
`gpt-5-mini` on 11 December 2026 (404 `model_not_found`). Decision: (1) the Anthropic provider repeats such a
call once without `output_config.format` and appends the schema to the system prompt
(`SCHEMA_IN_PROMPT_INSTRUCTION`, listed on the Prompts page); later calls with the same schema skip the
rejected attempt. The answer is validated against the Pydantic schema in both cases (the validator is
independent of the model, so no claim of correctness is trusted), and an invalid answer goes through the normal
repair loop. Only this specific 400 triggers the repetition; every other error is raised as before. The token
ledger records the call as usual; the rejected attempt consumes no tokens. (2) The default light model of
OpenAI becomes `gpt-6.1-terra`, the replacement OpenAI names for `gpt-5-mini` on its deprecations page. Model
IDs stay configurable (`MALC_OPENAI_LIGHT_MODEL` / settings dialog); the manifest pins the models of each
experiment, so experiments before and after the change are distinguishable.

### D-053 Current project in the header; experiments put their runs into it — ACCEPTED (owner, December 2026)
The owner asked to switch projects at the top and to keep runs and logs of an evaluation in the chosen project.
Decision: (1) the header has a project switcher on every page; the choice is kept in the browser
(`localStorage`), the Runs page also keeps it in the URL. It scopes the Runs page, the header's recent runs, the
default project of a new run and the Evaluation page. (2) `ExperimentDoc.project_id`: an experiment created
with a project chosen puts every run there (`POST /v1/eval/experiments` with `project_id`, unknown project =
404); `GET /v1/eval/experiments?project=` lists the experiments of a project. Without a choice, and for
experiments created before, the runs keep their own project `eval-<id>` (D-049 unchanged for them). The
project is organisational metadata as before: it never enters assembled context and never affects a gate.
(3) The stored activity log keeps 5000 lines (`MALC_EVAL_LOG_MAX`, was 1000), the Progress tab shows the newest
1000 below the unit table at full width, and `GET /v1/eval/experiments/{id}/log` downloads it.

### D-054 Tool support for user study E5: report without linked decisions, gate times — ACCEPTED (owner, December 2026)
The owner's study plan E5 (replay of case L3 with injected faults) needs (a) the analyst report without the
links to design decisions (task 4a) and (b) the time from "ready for gate" to the gate decision (UI spec §12).
Decision: (a) the report can be rendered with `links=false`: only the metrics table and the frequent attack paths,
without the copilot's explanations and without any decision (step a of task 4 asks for an explanation from the
numbers alone). It is a view only: the stored report, its validation (numbers from metrics, cited
decisions active and linked) and the LCO are unchanged; the UI keeps the choice in the URL (`?links=off`) so
the study leader can open a run in that condition. (b) Gate times are computed by deterministic code from
timestamps the LCO records anyway: ready = `checked_at` of the last passing validation of the stage before the
event (for a send-back, of the stage it came from); duration = gate event timestamp minus ready. A new
validated version (edit, regeneration) restarts the clock. No client instrumentation and no extra stored data,
so any exported run can be measured afterwards. Neither change touches assembled context, a gate condition or
a validator.

### D-055 Replay rounds in the fake provider; study case E5 as a copy of L3 — ACCEPTED (owner, December 2026)
Study E5 replays case L3 with two injected faults, and participants intervene (refine, override, reopen). With
fixtures addressed by stage, purpose and attempt, every repetition of a call replays the same answer, so a
corrected artifact could never appear. Decision: (1) `FakeLLMClient` looks for `<attempt>.r<n>.json` for the
n-th invocation of the same stage, purpose and attempt in a run and uses the highest existing round <= n,
falling back to `<attempt>.json`. The round is counted from the run's token ledger (successful entries), so it
survives a server restart and replays from an export. Fixture directories without round files behave exactly as
before (demo and L1–L3 unchanged). (2) The study fixtures are a copy of L3 in `eval/study/E5/fixtures`, built
by a script that documents every change; L3 and its probes stay as the evaluation uses them. (3) Recorded
copilot answers cannot follow a participant's free request: the second answer of stage 2 or 3 is the corrected
artifact whatever was asked, a stage-1 refinement keeps the language. This is disclosed to participants
(replay mode) and handled by the moderation script; it affects only E5, never the experiments Q1–Q10.

### D-056 Newest models selectable, defaults unchanged — ACCEPTED (owner, December 2026)
On 12 December 2026 OpenAI (`gpt-6.3-astra`, `gpt-6.2-sol`) and Google (`gemini-4-carbon`, `-neon`, `-hydrogen`,
`gemini-3.8-flash`, `gemini-3.5-flash-lite`) had newer models than the defaults; Claude's defaults were current
(`claude-fable-5-2` and `claude-haiku-5-5` exist besides them). The owner chose to offer them without changing the
defaults. Decision: `config.EXTRA_MODELS` lists them; `allowed_models()` returns the defaults first, then the
extras (a configured `MALC_LLM_ALLOWED_MODELS` still replaces the list). Defaults stay as in D-052, so runs and
experiments keep their models unless a model is chosen deliberately; the manifest and the ledger record the model
of every call. The new models use the existing provider code (no model-specific parameters); a model the API
rejects shows up in the key check ("Test key") and the experiment dry run before any paid run.

### D-057 Replay mode switchable in the UI — ACCEPTED (owner, December 2026)
The owner wants to switch to the fake provider in the tool without restarting the server in fake mode. Decision:
the fake provider is always selectable (when client selection is on) and its "models" are named replay sets
`replay:<set>`, resolved by the server: `replay:e5-study` → `<eval dir>/study/E5/fixtures`, `replay:demo` →
`MALC_DEMO_FIXTURES_DIR` (default `cases/demo/fixtures`; `/app/demo-fixtures` in the image). A client sends only
the set name, never a path; unknown names are rejected (422). A replay set answers main and light calls; fixture
recording is off for replay requests. `fake-main`/`fake-cheap` (the server's own `MALC_FAKE_FIXTURES_DIR`) stay
available only on a server started in fake mode, as before. The settings dialog has a "Replay mode (fake)" switch
that selects the fake provider and restores the previous provider when switched off. The ledger records provider
`fake` and the set, so a replayed run is never mistaken for a live one. A run should not mix live and recorded
answers (the dialog says so); since D-061 the token ledger enforces it.

### D-058 Replay corrects a fault only when the request names it — ACCEPTED (owner, December 2026)
Under D-055 the second copilot call of stage 2 or 3 in an E5 run always returned the corrected artifact, whatever
the participant asked, so a corrected artifact did not show that the fault was found. The owner chose to tie
the correction to the request. Decision: a round fixture may have a condition `<attempt>.r<n>.when.json`; the
round answers only when the prompt has a *current* section (refinement, not a regeneration from scratch) and
either the current artifact already matches `current.fixed` (a correction, e.g. a hand edit, is never undone)
or the analyst's *instruction* section matches `instruction.pattern`; otherwise the next lower round answers.
Sections are cut from the prompt by the markers of the stage services, so the context (which quotes the system
description) never counts. E5 uses keyword patterns for F1 and F2 (English and German). Limits: the replay
cannot combine the correction with other requested changes, and a request that describes the fault without any
keyword is not recognised; the moderation notes say so. `check_replay.py` covers unrelated requests,
regeneration, German requests and a hand correction followed by an unrelated request.

### D-059 Engine semantics from mal-simulator — ACCEPTED (owner, December 2026; settles the open point of D-010/D-027)
The owner wants the MAL semantics of the simulation to come only from the MAL tooling, not from own rules.
mal-toolbox 2.11 builds the attack graph but no longer contains traversal rules (its `analyzers` package is
empty); they live in mal-simulator (same mal-lang project, requires mal-toolbox ≥ 2.11). Decision: the
stage-3 engine calls `malsim.mal_simulator.graph_utils.node_is_blocked` and
`malsim.mal_simulator.graph_processing.calculate_necessity` (mal-simulator 3.3.1, pinned) on the mal-toolbox
attack graph and keeps only the Monte Carlo loop (seeded sampling, earliest-compromise propagation, common
random numbers - D-010, D-011), which mal-simulator does not offer. Effects: a defense no longer blocks an OR
step that has an attack parent; entry points are never blocked; `E`/`!E` are conditions from the instance
model. Engine version `mal-copilot-mc-1.1`. The qualitative reachability (D-027) already follows these
rules; a test checks that both reach the same steps. Demo, L1–L3 and E5 metrics are unchanged apart from the
version string (none has a defense on an OR step or an existence step). mal-simulator writes
`logs/malsim_log.txt` relative to the working directory on import; it is imported once from the temp
directory (`validators/maltoolbox_env.malsim_rules`).

### D-060 Replay conditions read named call inputs — ACCEPTED (owner, December 2026; refines D-058)
The D-058 conditions cut the prompt at marker strings copied from the stage services; rewording a prompt
would have switched a correction off without an error. Decision: a refinement call carries its inputs as
`CallContext.sections` (`current` = the current artifact as the prompt shows it, `instruction` = the
analyst's request); a `*.when.json` keeps only `current.fixed` and `instruction.pattern`. The sections are
metadata of the call, never sent to a provider. Behaviour of E5 is unchanged (`check_replay.py`).

### D-061 One answer source per run — ACCEPTED (owner, December 2026; closes the gap noted in D-057)
D-057 allowed switching to replay mode in the UI but nothing prevented a run from mixing live and recorded
answers, which breaks the round counting of D-055 and the interpretation of a run. Decision: the token
ledger rejects a call whose answer source differs from the run's earlier calls (sources: `live`, a named
replay set `replay:<set>`, `fake` = the server's own fixtures), with HTTP 409 `ANSWER_SOURCE_MIXED`. Live
providers and models may still change within a run (all of them are `live`). A branch run has its own ledger
and may use another source.

### D-062 Gate events record their origin; the evaluation actor is reserved — ACCEPTED (owner, December 2026)
The actor of a gate event is a name the client sends; the human approval of the Validated Handoff Protocol
rested on it alone, and a client could have claimed to be the evaluation engine (`eval-auto`). Decision: every
gate event records its `origin` - `api` (web UI or another HTTP client), `cli` or `eval` - taken from the calling
code path (a context variable set by the CLI and by the evaluation engine per unit), never from the request.
The API refuses the actor `eval-auto` (HTTP 422). Events written before D-062 have no origin. The prototype keeps
its shared access code (D-033); a per-person login is out of scope and would replace the free actor name.

### D-063 Runs can be deleted; branches stay, evaluation runs are refused — ACCEPTED (owner, December 2026)
The owner asked for a way to delete runs; until now a run could only be moved between projects (D-049), so
failed tries and test runs stayed in the list forever. Decision: `DELETE /v1/runs/{id}` (CLI `runs delete`, a
delete action with confirmation in the runs list) removes the run document and every blob below
`runs/<id>/`. This is the only operation that removes a run; the repository stays append-only for everything
inside a run. Deletion does not cascade: a branch holds its own copies of all blobs it took over (D-041), so it
stays complete; its `forked_from` keeps the parent's id and name, and run summaries flag `parent_deleted`.
Runs of an evaluation experiment (`eval_tag` set) are refused with HTTP 409 `RUN_IN_EXPERIMENT`, because the
experiment's units, recordings and scores refer to them; they go with their experiment. A deleted run cannot
be restored except by importing an earlier export.

### D-064 UI redesign and lifecycle visualisations; replayed iterations are not results — ACCEPTED (owner, December 2026)
The owner asked for a UI that follows UX practice instead of looking generated, plus four views: the language as
a graph in stage 1, coverage and gap report together in stage 2, the attack steps of every asset, and where the
attackers are in the simulation. Decision (UI-M9, UI-M10; proposal and audit in the owner's design document):
- *Visual system.* One accent colour, only for actions and links; green, amber and red only for validator
  results and attack state, never for decoration or asset types. IBM Plex Sans/Mono, self-hosted (no request
  to a font CDN). Dark by default (the E5 material shows it), light or system on request, stored per browser.
- *Layout.* A sidebar (project, sections, recent runs, model, settings) replaces the top bar. The workspace
  shows a context summary; the full LCO opens as a drawer or on `/runs/:id/lco`, so the stage gets the width.
  The gate is a review: the independent checks as a table, the decision (supervisor, comment, approve,
  reopen, override) in its own panel; override stays visually separated with its consequence spelled out.
- *Language graph.* Built from the validated `mal_json` artifact only (asset types, `extends`, associations,
  `reaches`); only plain `step` and `field.step` expressions are followed, others are shown as text. The
  attack steps of an asset (own and inherited, `+>` appended) show in the language graph and, with the defense
  state of the instance model, next to the assets of stage 2.
- *Coverage and gaps* are one table: every component of the description with what it became in the model,
  or why the language cannot express it and which type comes closest; the send-back action sits there.
- *Attacker view.* `GET /runs/{id}/simulation/trace` replays one iteration of an approved configuration with
  the engine's own seed and draw (same `_draw` as `run()`), once per attacker from its own entry points and
  once combined; the combined replay equals the engine's iteration (unit test). It is computed on request,
  never stored as an artifact, and feeds no metric, report or LCO entry: the numbers stay those of D-010 over
  all iterations. Per-attacker replays are a visual aid; the engine treats attackers as one combined set.

### D-065 Project documentation in the UI — ACCEPTED (owner, December 2026)
The owner asked for one place in the UI with access to all READMEs. Decision: a "Documentation" entry in the
sidebar opens `/docs`, which lists every `README.md` of the repository (dependency, virtual-environment and
hidden folders are skipped) and the Markdown files of `docs/`, and renders the chosen file with the same safe
Markdown renderer as the reports (no raw HTML, no remote images); links between listed documents stay in the
app. The API serves them read-only (`GET /v1/docs`, `GET /v1/docs/content?path=`), only paths from that list,
from `MALC_DOCS_DIR` (default: the repository; the container image copies the files to `/app/repo-docs`).
The documents sit behind the access code of a public deployment like every other endpoint (D-033).
The READMEs of the reference copies `MAL-LLM Backend/` and `MAL-LLM Frontend/` are left out: one is a
placeholder, the other a generator template, and neither documents this project. A README review with the
owner also removed the superseded `eval/regression/` folder (its inputs are the cases `eval/cases/R`, `T1`–`T5`).

### D-066 ExPerT alignment once over all matched evidence by default — ACCEPTED (owner, December 2026; refines D-043)
The dry run of a stage-1 experiment estimated about 2000 judge calls per judge for 20 units, nearly all from
ExPerT 3c/3d run per matched pair (FR-22: 3 + 2 × pairs calls per artefact and judge, 43–171 for T1–T5).
Decision: `MALC_EVAL_EXPERT_ALIGNMENT` defaults to `combined`: 3c and 3d run once each over all matched
evidence, 5 judge calls per artefact and judge. This is how the ER 2025 results were produced, so the content
and style levels stay comparable with the reference rows. Precision, recall and F1 are unchanged (they come from
3a/3b and are computed by code). `per_pair` stays available for a finer analysis; every ExPerT record stores
the mode it used (`alignment_mode`).

### D-067 Evaluation fixes after the first Q1 run — ACCEPTED (owner, December 2026; refines D-043, D-044, FR-16, FR-28)
A review of the first Q1 run (case R, three providers × copilot/baseline, five repetitions) found four defects.
(1) The OpenAI judge failed on every unit: GPT-5 models accept only their default temperature and reject the
judge temperature 0 with HTTP 400. The failed records were left out of the majority, the headline and the
agreement without any notice, so "majority" silently became a two-judge vote. Decision: per-judge temperature
`MALC_EVAL_JUDGE_TEMPERATURES` (default `{"openai": null}`: no temperature sent; the model's default applies,
so the OpenAI judge is not deterministic at temperature 0 - reported as such); failed judge records are
reported in the activity log, in a banner on the Judges and Results tabs with "Score again" (repeats only the
failed records), and in `judge_status.json` of the export; the agreement lists only judges that answered.
(2) OpenAI structured output ran with `strict: false`, so 3 of 5 OpenAI baseline answers omitted required
fields (e.g. a TTC object with only `type` and `λ`) and failed as "answer does not match the legacy schema" -
a harness failure, not a property of the baseline. Decision: strict mode with a strict variant of the
portable schema (all properties required, optional ones nullable; the added nulls are removed before
validation so defaults apply); only a schema strict mode cannot express, or one OpenAI rejects, falls back to
`strict: false` with a warning. (3) The manifest had `commit: null` in the container image (no `.git`), and a
temperature of `null` did not say what was sent. Decision: build argument `GIT_COMMIT` (set by
`deploy/deploy.sh`), a logged warning for an experiment created without a commit, "provider default" for
temperatures that are not sent, and an explicit `retrieval` entry. (4) The export lacked the paper tables and
the ER 2025 reference. Decision: the zip holds tables A-C (as far as the experiment's cases contribute), the
reference and the judge status. (5) Found while checking the other templates: a condition with retrieval
"on" (Q4) ran without retrieval when the image was built without `WITH_RAG=true`, so Q4 would have compared
"off" with "off". Decision: creating such an experiment is refused (`RETRIEVAL_UNAVAILABLE`) unless the
manifest's retrieval is "on". Consequence for the paper: runs made before this decision have no commit and
OpenAI baseline failures caused by the harness; Q1 is re-created rather than patched.

### D-068 Q3 on the MITRE cases with the cheap model; case R stays — ACCEPTED (owner, December 2026)
In the first Q1 run every copilot run compiled case R on the first attempt with the main model of all three
providers, so the repair loop never ran; Q3 on R with the main model would compare repair budgets that are
never used. Decision: Q3 runs T1–T5 (harder, prose input) with the provider's cheap model, selected by a new
factor `model` (`main` | `cheap`, default `main`). The first-attempt rate of the main model is reported from
Q1/Q2 (compiler scorer, attempts), so the paper states both: how often a strong model needs repair, and what
repair recovers when first attempts fail. Case R saturates the requirement measure (all conditions at 0-3
missing requirements of 20, REQ-15 strict fails for every pipeline because none uses the name "AuthData"); it
is kept unchanged because it is the only case with published ER 2025 syntax and semantic error counts. Q1
answers the syntax question; the semantic quality claim rests on Q2 (ExPerT on T1–T5).

### D-069 Evaluation design from the paper's claims — ACCEPTED (owner, December 2026)
The owner ranked the claims: core (RQ2/RQ3) = the LCO context handoff improves downstream stages over a
file-only handoff (Q6, Q7, Q9); secondary = the new stage 1 is at least as good as MAL-LLM of ER 2025 (Q1, Q2);
no claim about which model is best. Generators are varied only where they secure a claim. Decisions:
(1) One fixed main model for Q2-Q9, chosen by criteria written down before Q2 runs (non-preview pinned
version, availability through the revision, cost; `docs/evaluation_protocol.md`). (2) Q1 keeps three
families as the robustness check of the stage-1 claim (the copilot compiled 15/15 with all three, the
baseline 0/5-5/5 depending on the model), retrieval off for both pipelines, units run one at a time
(`sequential: true`) because the time per method is reported; the first-attempt compile rate is the main
measure (the baseline has a single call; column "Compiles 1st attempt" in table A). (3) Q2 = main model ×
{copilot, baseline} with retrieval off; table B decomposes ExPerT F1 into a = ER 2025 output scored by the
same judges (Q2b), b = historical prompt with the main model, c = copilot with the main model: a -> b is model
progress, b -> c the method gain. Comparisons stay within one judge procedure; the published ER 2025 F1 is
a calibration column only. (4) Q6b: small repetition of Q6 (L1, full vs. artifact_only) with a second model
family, because a reviewer will ask whether the context gain depends on one model. (5) Offline fixtures of
the baseline for T1-T5 are converted from the ER 2025 outputs (`eval/tools/baseline_fixture_from_mal.py`).

### D-070 Main model of the evaluation: GPT-5.5, snapshot gpt-5.5-2026-04-23 — ACCEPTED (owner, December 2026)
Chosen by the criteria of D-069 before Q2 runs: a pinned non-preview version (Gemini 3.1 Pro is still a preview;
GPT-5.5 has the dated snapshot `gpt-5.5-2026-04-23`), availability through the revision, cost. Consequences:
the headline judges are Claude and Gemini, both at temperature 0; the OpenAI judge (no temperature, D-067) is
the self-family judge and only measures self-preference; Gemini, a preview, serves only as a judge whose
answers are cached. The evaluation server runs with `MALC_LLM_PROVIDER=openai`,
`MALC_MODEL_MAIN=gpt-5.5-2026-04-23` (`deploy/deploy.sh`: `MODEL_MAIN`) and
`MALC_EVAL_JUDGE_MODELS={"openai":"gpt-5.5-2026-04-23"}`; the snapshot is selectable in the UI. Q6b runs with
Claude as the second family. The Q1 pilot checks the models in the manifest.

### D-071 The evaluation's "main" model is fixed in the code — ACCEPTED (owner, December 2026; refines D-070)
The owner wants no setting in Google Cloud after the merge. The factor level "main" therefore no longer means
the provider of ordinary runs: it is `eval_main_provider` / `eval_main_model` (defaults `openai` and
`gpt-5.5-2026-04-23`), also for the fixed stage-1 run of Q6. Ordinary runs keep `MALC_LLM_PROVIDER`; offline
(`fake`) "main" stays fake. The OpenAI judge defaults to the same snapshot. The OpenAI provider's models in
Q1 use the same pinned snapshot. The Cloud Build file also takes the commit from a trigger's `COMMIT_SHA`.
Q4 still needs an image with `WITH_RAG=true`, because retrieval is built into the image.

### D-072 Retrieval is built into the image by default — ACCEPTED (owner, December 2026; refines D-071)
`WITH_RAG` now defaults to `true` in the Dockerfile, `deploy/cloudbuild.yaml` and `deploy/deploy.sh`, so Q4
runs after a normal deploy. The image is larger (faiss, embedding model); `WITH_RAG=false` builds it without.
Ordinary runs on the image now use CAPEC retrieval as the original MAL-LLM did (the index path was already
set; without the extra it was ignored). Q1 and Q2 stay at retrieval "off" for both pipelines.

### D-073 Retrieval is explicit in every experiment template — ACCEPTED (owner, December 2026; refines D-069, D-072)
With retrieval built into the image (D-072), the factor level "default" (= the server setting) would have turned
retrieval on in Q3, Q6, Q6b, Q7 and Q9 and in the fixed stage-1 run of Q6. All templates now set retrieval
"off" explicitly; only Q4 varies it ("on" and "off"). Results therefore do not depend on how the server is
built or configured.

### D-074 Settings are changed in the running tool, not by environment variables — ACCEPTED (owner, December 2026)
The owner wants no environment variable to be needed for using or evaluating the tool. Every setting that is
not needed to start the service and is safe to set from a browser is editable on the UI page *Server
settings* (`/settings`) through `GET|PUT|DELETE /v1/settings`. Overrides are one JSON document in the
key-value storage (`settings/runtime.json`, D-015), validated against the types and bounds of `Settings`,
recorded with time and supervisor name, and applied to every route from the next request on (cache of 10 s
across instances); `null` returns a setting to its start value. Environment variables and `.env` remain the
start values. Not editable, on purpose: storage location (the overrides live there), secrets (keys stay per
browser, D-029; the server never stores a browser's key), server file paths (`malc`, RAG index, fixtures,
eval and docs folders), the deployment's security switches (`client_llm_selection`, CORS, access code) and
`context_mode` (fixed per evaluation condition, D-045). Settings the LLM client does not use keep the client;
a running experiment reads the current values, so change evaluation settings between experiments. The CLI
keeps reading the environment only.

### D-075 Evaluation as a list of experiments and one page per experiment — ACCEPTED (owner, December 2026; refines FR-33)
The six tabs mixed a library (cases), steps (experiments, progress) and an action (export), and the selected
experiment appeared and disappeared with the tab. Following the list–detail pattern for objects (NN/g "Tabs,
Used Right"; Carbon; Material), `/eval` is now a table of experiments with **New experiment** and, behind a
switch, the reference cases; `/eval/new` is the form; `/eval/<id>` is one experiment with the action that fits
its status and the export menu in the header and three tabs for the same experiment: Run, Results, Judges.
Cancel asks for confirmation. A draft whose pilot has run is labelled "Pilot done". Old `/eval?exp=…` links
redirect. No function was removed; the UI change does not affect results.

### D-076 The evaluation's cheap model is fixed in the code — ACCEPTED (owner, December 2026; refines D-068, D-071)
The factor level "cheap" (Q3) on the main provider no longer follows `DEFAULT_MODELS` or `MALC_MODEL_CHEAP` of
ordinary runs: it is `eval_cheap_model`, default `gpt-6.1-terra`, editable on *Server settings* (D-074).
OpenAI publishes no dated snapshot of GPT-6.1 Terra (only `gpt-6.1-terra`, checked December 2026), so this ID
is the most precise pin available; every run's manifest records it, and a later snapshot means a new ADR.

### D-077 Evaluation experiments can be deleted, with all their runs — ACCEPTED (owner, December 2026; refines D-063)
The owner asked to delete evaluation runs too. D-063 refuses a single run of an experiment because units,
recordings and scores refer to it and said the runs "go with their experiment", but there was no way to delete
an experiment. Decision: `DELETE /v1/eval/experiments/{id}` (CLI `eval delete`; UI: experiment list, experiment
header, and the delete action of an evaluation run in the runs list, which offers to delete its experiment)
removes every run tagged with the experiment, the blobs of the pseudo run `eval-<id>` (recordings, raw judge
answers, score blobs), the score records and the experiment document, in that order, so an interrupted
deletion can be repeated. The own project `eval-<id>` (D-049) is removed when it is empty; a chosen project
(D-053) stays. A single evaluation run still cannot be deleted on its own. Refused with HTTP 409 while the
experiment runs (`EXPERIMENT_STILL_RUNNING`) and while another experiment analyses its runs (derived Q8 via
`source_experiments`, replay Q10 via `source_run_id`; `EXPERIMENT_IN_USE`), so no result loses its source.
The shared judge-answer cache (keyed by content hash) is kept. Deleted experiments can only be restored from
an earlier export archive; results already reported in the paper must be exported before deletion.

### D-078 The supervisor can discard open questions as not relevant — ACCEPTED (owner, December 2026; refines D-034, D-039)
The owner asked to mark questions as not relevant and so discard them. Until now an open question could only
be answered (D-034) or retired by the protocol (D-039), so irrelevant questions stayed as gate warnings and in
the Tier 1 context of the target stage. Decision: a new question status `dismissed`. The supervisor (name
required, optional reason within the resolution cap) moves `open → dismissed`
(`POST /v1/runs/{id}/questions/{qid}/dismiss`); `restore` moves it back to `open` and clears the dismissal.
A dismissed question appears in no assembled context, no digest material and no gate warning; a digest that
cites it fails validation (`DIGEST_QUESTION_DISMISSED`); it cannot be answered (`QUESTION_DISMISSED`) until
restored. It stays in the LCO with who, when and why, for the audit trail and the hand-over package. Only
the question is discarded: the gap behind a gap question stays in the gap report and in the results, so a
dismissal never hides a modelling gap (design rule "flag, never invent"). A dismissed gap question is not
raised again while the gap exists and is superseded when the gap closes (D-039). Answered and superseded
questions cannot be dismissed. This is a human action in the LCO like an answer, not an LLM claim.

### D-079 Six use cases replace the experiments Q1–Q10 — ACCEPTED (owner, December 2026; refines D-044, D-045, D-069, D-070)
The owner narrowed the evaluation to six use cases and allowed historical problems, such as the role swap of
the ER 2025 representation, to be fixed. Templates `eval/experiments/A-SYN, A-ROLE, A-SEM, A-CAL, B-ADH, B-OVR`
replace Q1–Q10; the protocol is rewritten (`docs/evaluation_protocol.md`). The engine keeps the former kinds
(repair and retrieval ablation, derived analyses, replay) for stored experiments and overrides, without
templates.
- **A-SYN** (Q1) keeps the Run2-Prep data; it is not rerun and not reduced to Gemini. The new scorer
  `legacy_defects` counts silent defects of the baseline answers that no compiler sees (AND → OR, unknown step
  type, TTC order against the MAL order, variance as standard deviation, dropped TTC parameters); it can be added
  to stored units with `eval score --scorer legacy_defects` (API: `scorers` in the score body).
- **A-ROLE:** new pipeline `baseline_rolefix` = the unchanged historical prompt and schema, with the end1/end2
  role names swapped before the unchanged transpiler. This yields the association line of the ER 2025 notebook
  (D-044), identical for every model, no invention. Finding during the build: the role fix alone makes the
  stored ER 2025 MAL-LLM output compile with malc (without it: `MALC_SEMANTIC`). Table A shows baseline / role
  fix / copilot per provider; companion experiments are passed as `also`.
- **A-SEM:** Gemini pinned to the stable, non-preview `gemini-4-argon` (Google's model list, checked
  2 November 2026), through the new ExperimentSpec field `models` (provider → model for factor level "main").
  `gemini-3.1-pro-preview` remains the default of ordinary runs and the Gemini judge. 3 repetitions. Table B is
  reported **per judge** (a, b, c, b − a, c − b for F1, precision and recall) with a row "sign agreement" (the
  sign the other-family judges agree on); no pooled value and no α on aspect level as a quality criterion.
- **A-CAL** (Q2b) gives a for table B and the re-scored rows of table A; it keeps the deterministic compiler
  (no model call). Published ER 2025 F1 is calibration only.
- **B-ADH** (Q6) and **B-OVR** (Q7) use the case's reference language as stage 1 (`fixed_stage: reference`)
  with six reference decisions per case (`eval/cases/L*/references/decisions.yaml`), persisted as
  human-directed decisions. Stage-1 probes bind to a reference decision by key (`ref`) instead of names or
  keywords; the old pilots were noise because stage 1 was generated (L1 8/8 not applicable). The owner approved
  the reference decisions and probes on 17 December 2026 (`probes_frozen: true`); the pilot (L1–L3 × {full,
  artifact_only} × 1, field `pilot`) still checks applicability, and a change needs an ADR. Hypotheses are written into the templates (field `hypotheses`) and the table footers.
- **B-OVR:** perturbation `override_reference_decision` overrides one designated reference decision at gate 1,
  records its counter-convention (predicate `link_field_unused`) as the replacement, resubmits the unchanged
  language, approves and regenerates stages 2–3. New scorer `override_probe` evaluates the probe of the
  overridden decision on the artifacts before the gate event and after it, whatever the decision's status (the
  old probe scorer only looked at active decisions and so did not measure criterion ii).
- **Tables:** A (case R), B (per judge), C (B-ADH with H1/H2 rows), P (probes per context mode, artifact_only
  ≥ 95 % marked non-discriminating, reported not removed), D (B-OVR criteria i–iii with the artifact_only level
  from a B-ADH companion). The lifecycle fixtures of L1–L3 are renumbered for the reference decisions.

### D-080 The paper's evaluation starts with one button — ACCEPTED (owner, December 2026; refines D-075, D-079)
- **Context:** the six use cases (D-079) had to be created and started one by one, each waiting for the
  previous one. The owner asked for one button that runs the whole evaluation of the paper.
- **Decision:** **Run paper evaluation** on the experiment list (`POST /v1/eval/suite/start`, CLI
  `eval suite`) runs the selected use cases (default all six) one after the other in the order of the protocol
  §5: A-CAL, A-SYN, A-ROLE, A-SEM, B-ADH, B-OVR. Each uses the experiment with the template's ID: it is created
  from the unchanged template if missing, skipped if `finished`, otherwise run (or resumed) exactly like
  Start, scorers and judges included. Options: pilots only; offline (fake generators and judges for
  experiments the suite creates). Credentials of all selected use cases are checked before anything starts.
  The suite stops at the first experiment that does not finish (paused, cancelled, error); **Stop** pauses the
  current experiment. Starting again continues, because finished units are not run again. The state is one
  document `eval_suite.json`; a suite whose worker is gone shows `interrupted`. No template, probe or counting
  rule changes; the protocol's human checks after each pilot stay with the owner, the suite only saves the
  clicks between them.

### D-081 A-SEM generates with gemini-4-carbon instead of gemini-4-argon — ACCEPTED (owner, December 2026; refines D-079)
- **Context:** the first full A-SEM run (17 December 2026) failed on every unit: Google answers
  `404 NOT_FOUND` for `gemini-4-argon` ("no longer available to new users") and names `gemini-4-carbon` as the
  replacement. No A-SEM unit produced an artefact, so no result is known when the model changes.
- **Decision:** A-SEM pins `gemini-4-carbon` (stable, non-preview; selectable since D-056) for both pipelines,
  copilot and historical baseline. Everything else in A-SEM is unchanged.
- **Comparability:** A-SEM compares copilot and baseline with the same model inside the experiment, so its
  claim is unaffected. A-SYN and A-ROLE (Run2-Prep) use the main model of each provider family, never argon,
  so they stay as they are. The published ER 2025 F1 values were calibration only (A-CAL) and are not compared
  model for model. An A-SEM experiment created before this change keeps `gemini-4-argon` in its stored spec and
  must be deleted and created again from the template.

### D-082 A-ROLE and A-CAL kept with a commit reconstructed from the prompt hashes — ACCEPTED (owner, 18 December 2026; deviation from the protocol §3)
The final A-ROLE and A-CAL experiments (both finished on 17 December 2026) were created by an image built
without `GIT_COMMIT`, so their manifests say `commit: null`. The protocol (§3, written before the runs) says such
an experiment is not used. The owner decided to keep both instead of rerunning them, because the commit can be
reconstructed deterministically and the results were reviewed before this decision only for plausibility, not
selected by outcome.
- **Reconstruction:** `eval/tools/match_manifest_commit.py` compares the 45 `prompt_hashes` of a manifest with
  every commit of a range (`git show` + sha256, no model). Both manifests match exactly the same commits:
  e195654, b4815de, 1618c43, 34976ec, 168f143 on main and ebf9010, 5e386ff on the branch of D-080/D-081.
  The pipeline `baseline_rolefix`, the scorer `legacy_defects` and the templates A-ROLE/A-CAL exist only from
  1618c43 on, which leaves 1618c43 … 5e386ff. Between these commits nothing that shapes A-ROLE or A-CAL changed
  (`src/mal_copilot/evaluation`: only `service.py`/`suite.py` of the one-button suite; `eval/experiments`: only
  the B-ADH and A-SEM templates). The results are therefore cited with **commit 168f143 (reconstructed and
  confirmed by replay, D-082)**;
  the tool output is kept in `docs/notes/commit_reconstruction_A-ROLE_A-CAL.md`.
- **Confirmation by offline replay (owner's addition, 18 December 2026):** `eval/tools/replay_export.py`, run
  in a checkout of 168f143 on the unpacked exports, writes the recorded model answers back as fixtures, runs
  every unit again with the `fake` provider under its condition, and re-scores with the stored judge answers
  (no model call). Result: **A-ROLE** 15/15 units with the same sha256 of the final MAL source and the same
  validator outcome, 90/90 score records identical (values, decisions, answer hashes) with all 45 judge call
  records byte-identical (system prompt, prompt, schema, model, temperature, answer); **A-CAL** 30/30 score
  records identical, 81/81 judge call records byte-identical; validator `maltoolbox-2.11.0+malc 0.2.0` as in
  the runs. Not replayable: the scorer `cost` (live latency and tokens). A negative control (one space added to
  the requirements prompt and the role swap removed) makes 15/15 units and 75/90 records differ, so the check
  detects such changes. This closes the gap of the prompt hashes for the evaluation code (transpiler, role
  fix, validator, scorers). The runs started at 18:11 UTC on 17 December; 168f143 was the head of main then
  (no later commit on main until 18 December). Paper wording: "commit determined post hoc and confirmed by
  offline replay". Output in `docs/notes/commit_reconstruction_A-ROLE_A-CAL.md`.
- **Limits, reported in the paper's validity section:** the replay reproduces processing and scoring of the
  recorded answers; it cannot reproduce the model calls themselves (they are the recorded data). Models are
  recorded in the manifest as before (`gemini-3.1-pro-preview`, `claude-opus-5-5`, `gpt-5.5-2026-04-23`).
- **From now on** the rule of §3 stands: deploy only with `deploy/deploy.sh` (sets `GIT_COMMIT`); the pilot
  check of §5 looks at `commit` before the full run. A further experiment without commit needs its own ADR.

### D-083 Experiment exports are streamed — ACCEPTED (December 2026; refines FR-14)
`GET /v1/eval/experiments/{id}/export` built the whole zip in memory and returned it with a `Content-Length`.
Cloud Run rejects a buffered HTTP/1 response above 32 MiB, which the browser reports as "site wasn't available";
the lifecycle experiments (B-ADH: 45 runs with all blobs) exceed that. The archive is now written to a spooled
temporary file (memory up to 8 MiB, then disk) and streamed in 1 MiB chunks without `Content-Length`. The
content and the byte-identical determinism of the archive are unchanged.

### D-084 No blocking work on the event loop; idle shutdown of the single instance — ACCEPTED (owner report, December 2026)
Owner report: the deployed server "keeps interrupting / timing out". Two causes in the prototype, not in the
Cloud Run limits (timeout 3600 s, max-instances 1, CPU always allocated are correct):
(1) Some `async def` handlers ran blocking work directly on the event loop of the single uvicorn process:
the legacy `/generate-mal` (LLM calls and malc, minutes), `/v1/runs/{id}/images` (vision LLM call),
`/v1/toolbox/validate|analyze` (CPU-bound analysis) and `/v1/runs/import` (bucket writes). While one of them
ran, every other request of every user, including UI polling, waited and could time out in the browser.
Decision: such work runs in the thread pool (`run_in_threadpool`), as the `def` handlers already do.
(2) With `--min-instances 0` Cloud Run may shut down an instance after up to 15 minutes without requests,
even with instance-based billing; an experiment in the background worker (D-048) then becomes `interrupted`
when nobody keeps the experiment page open. Decision: `deploy/deploy.sh` takes `MIN_INSTANCES` (default 0,
no idle cost) and `MEMORY` (default 2Gi); set `MIN_INSTANCES=1` for evaluation campaigns. A durable job queue
remains out of scope (D-048).
(3) The owner's logs also showed `scorer requirements failed ...: partially initialized module 'httpx' has no
attribute 'TimeoutException' (most likely due to a circular import)`: the judges run in parallel threads and
each provider client imports its SDK lazily, so the first calls imported `httpx` concurrently and Python's
import-deadlock detection handed one thread a half-initialised module. Decision: `preload_sdks()` imports the
installed SDKs once in the calling thread; the API calls it at start, the experiment run and the scoring
before they start threads.

### D-085 Documentation ablation B-DOC / B-DOC-OVR and info-field measurement — PROPOSED (owner request, 21 December 2026; follow-up after B-ADH and B-OVR)
B-ADH refuted H1: every probe held in every context mode. The discussion explained this with "the artefact
carries its own rationale" (the reference languages document every element with `user info`), which was
untested. Owner request: test this explanation cheaply and measure how much MAL languages document themselves.
- **B-DOC** = B-ADH and **B-DOC-OVR** = B-OVR with one change: the shared stage 1 is the reference language
  with every description emptied (`ExperimentSpec.reference_documentation: stripped`; `strip_documentation` in
  `evaluation/documentation.py`). Element names, steps, distributions, defenses and associations are
  unchanged (test). Cases, frozen probes, reference decisions, context modes and main model are those of
  B-ADH / B-OVR. Repetitions 3 (27 + 9 units) instead of 5, to stay near the requested 15–30 units; no_decisions
  is kept because it separates the decisions from the glossary (next point).
- **Glossary.** Without user info the stage-1 approval asks the cheap model for a glossary of every element
  (D-019, normal behaviour for undocumented languages). It is part of the context of full and no_decisions,
  not of artifact_only. full − no_decisions is therefore the contribution of the recorded decisions,
  no_decisions − artifact_only that of the model-written glossary and digest. Offline answers:
  `eval/fixtures/reference_run_undocumented/<case>` and `eval/cases/<case>/fixtures/dsl/glossary/1.json`
  (placeholders, `eval/tools/build_undocumented_fixtures.py`; the latter is asked for only after the gate-1
  override of B-DOC-OVR re-approves stage 1).
- **Status in the paper.** B-DOC and B-DOC-OVR were defined after the B-ADH / B-OVR results were known. They are
  reported as a follow-up that tests one explanation, not as part of the protocol fixed before the runs; their
  hypotheses (H-DOC1–3, B-DOC-OVR i–iii) are fixed in the templates before their first run and a null result
  is reported as a result.
- **Manifest hashes.** The new spec field is left out of the manifest body when it has its default (`as_is`),
  so the manifest hashes of existing experiments (B-ADH, B-OVR) do not change and their done units are not
  rerun.
- **Info-field measurement.** `eval/tools/measure_info_fields.py` counts assets, attack steps, defenses and
  associations with a non-empty info field in pinned public MAL languages (coreLang, enterpriseLang,
  vehicleLang, icsLang, tyrLang, exampleLang; languages that include coreLang without its elements), in the
  reference languages L1–L3 and in the MAL-LLM outputs of ER 2025. Result and reading in
  `docs/notes/info_fields.md`: the public languages document 77–100 % of their steps (coreLang mostly with
  developer info); the MAL-LLM outputs and exampleLang document none. The measurement counts presence, not
  whether an info field states a rationale.
- **Paper claims.** None changes before B-DOC has run. The measurement already contradicts the assumption that
  historical public languages leave info fields empty; the owner decides how the discussion uses it.
