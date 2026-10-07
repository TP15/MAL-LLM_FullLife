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

### D-004 Storage: Cloud SQL for PostgreSQL + Cloud Storage — PROPOSED
- LCO metadata (runs, decisions, gate events, ledger, ...) in PostgreSQL (JSONB where useful). The same database
  later hosts the LangGraph checkpointer (WP6), so there is one stateful service.
- Artifact content in a versioned Cloud Storage bucket, content-addressed: `runs/{run_id}/{stage}/{sha256}.{ext}`.
- Both behind interfaces (`LCORepository`, `BlobStore`) with in-memory / local-filesystem implementations for
  tests. Switching to Firestore later means one new repository class.

### D-005 LLM access via Vertex AI with a service account — PROPOSED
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

### D-010 Monte Carlo method for stage 3 — OPEN (decide in WP5 M1)
Use mal-simulator if the pinned version supports TTC sampling with seeds and repeated runs. Otherwise implement
TTC sampling + earliest-compromise propagation over the mal-toolbox attack graph (OR = min, AND = max over
parents, plus sampled TTC). Record which one and why; it must be described in the paper.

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
