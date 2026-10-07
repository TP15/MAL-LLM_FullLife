# WP2 — Lifecycle Context Object & Validated Handoff Protocol (foundation)

> Prerequisite for WP3–WP5: every stage reads and writes the LCO through the APIs defined here.
> Decisions that apply: D-001, D-002, D-003, D-004, D-005, D-012, D-013, D-014.
> Paper mapping: this WP answers RQ2 and delivers D2.1 (schema library), D2.2 (state store + context assembler)
> and D2.3 (protocol specification).

---

## 1. Goal and principle

The LCO is the single, structured memory of a lifecycle run. It holds:
- the **validated artifacts** of each stage (by reference + sha256, content in blob storage),
- the **design decisions** that shaped them, with rationale, assumptions and the elements they affect,
- the **original user intent** (verbatim, immutable),
- **open questions** handed to later stages, a **glossary**, one **digest** per approved stage,
- an audit trail of **gate events** and a **token ledger**.

The **Validated Handoff Protocol** is a state machine on top of the LCO: a stage boundary can only be crossed
when the stage's primary artifact carries a passing `ValidationResult` from a deterministic validator **and** a
human approved it (D-001). Downstream copilots receive context only through the **context assembler**, which is
deterministic and never includes invalidated decisions.

WP2 itself is **stage-agnostic**. Stage-specific knowledge (what the primary artifact is, how to list its
elements, how to summarise it for a digest) is plugged in through a `StageAdapter` (§6). Tests use a dummy
adapter, so WP2 is complete and testable before WP3 exists.

## 2. Out of scope
LangGraph orchestration, queues/async workers, frontend (WP6). Stage copilots, validators and prompts (WP3–WP5).
Budget-aware degradation (WP5 M10 / WP6).

---

## 3. Package layout
```
src/mal_copilot/
  __init__.py
  config.py                 # Settings (pydantic-settings, env prefix MALC_)
  errors.py                 # shared exception types (§10)
  lco/
    models.py               # schemas (§5)
    ids.py                  # ID formats + qualified element names + prefix-match rule (§5.3)
    caps.py                 # write-time cap checks (§5.4)
    adapters.py             # StageAdapter protocol + registry (§6)
    protocol.py             # gate state machine (§8)
    assembler.py            # Tier 0 / Tier 1 context assembly (§9)
    digest.py               # DigestWriter (§11)
    export.py               # export/import of a run (§7.4)
  storage/
    base.py                 # LCORepository, BlobStore protocols (§7)
    memory.py               # InMemoryRepository
    localfs.py              # LocalBlobStore
    postgres.py             # PostgresRepository (SQLAlchemy 2 + psycopg 3)
    gcs.py                  # GCSBlobStore
    factory.py              # build repo/blob store from Settings
  llm/
    base.py                 # LLMClient protocol, CallContext, LLMUsage, results (§12)
    schema_utils.py         # Pydantic → Gemini-compatible schema (moved from legacy main.py)
    fake.py                 # FakeLLMClient
    recording.py            # RecordingLLMClient (writes fixtures from real calls)
    gemini.py               # GeminiClient (Vertex AI)
    ledger.py               # LedgerLLMClient decorator
  tier2/                    # optional M8
    transcripts.py
    recall.py
  cli.py
migrations/                 # Alembic
tests/
  unit/...
  integration/...
  conftest.py               # fixtures: repo impls, blob stores, dummy adapter, fake LLM
docs/protocol.md            # D2.3
```

---

## 4. Configuration (`config.py`)

`Settings(BaseSettings)` with `env_prefix="MALC_"`, `.env` support, cached accessor `get_settings()` and a
test helper to override values.

| Setting | Default | Purpose |
|---|---|---|
| `ENV` | `local` | `local` / `gcp` |
| `STORAGE_BACKEND` | `memory` | `memory` / `postgres` |
| `BLOB_BACKEND` | `local` | `local` / `gcs` |
| `LOCAL_BLOB_DIR` | `.data/blobs` | local blob root (gitignored) |
| `DATABASE_URL` | — | Postgres DSN (password via `DB_PASSWORD`, never inside the URL in config files) |
| `DB_PASSWORD` | — | injected from Secret Manager on GCP |
| `GCS_BUCKET` | — | artifact bucket |
| `VERTEX_PROJECT` / `VERTEX_LOCATION` | — | Vertex AI target |
| `MODEL_STAGE1` | — | main generation model ID (WP3 uses it) |
| `MODEL_CHEAP` | — | digest / rationale / glossary model ID |
| `LLM_TIMEOUT_S` | `120` | per call |
| `LLM_TRANSPORT_ATTEMPTS` | `5` | retries on 429/5xx/timeouts |
| `MAX_RETRIES` | `3` | validator-driven repair attempts (WP3+) |
| `RETRY_STRATEGY` | `patch` | D-008 |
| `CAP_SUMMARY` | `200` | `DesignDecision.summary` |
| `CAP_RATIONALE` | `600` | `DesignDecision.rationale` |
| `CAP_ASSUMPTION` / `CAP_ASSUMPTIONS_COUNT` | `200` / `10` | per decision |
| `CAP_QUESTION` | `300` | `OpenQuestion.text` |
| `CAP_GLOSSARY_DEF` | `160` | `GlossaryEntry.definition` |
| `CAP_INTENT_SUMMARY` | `800` | `StageDigest.intent_summary` |
| `CAP_COMMENT` | `1000` | `GateEvent.comment` |
| `TOKENS_PER_CHAR` | `0.25` | rough token estimate in the assembler |

---

## 5. Schemas (`lco/models.py`)

### 5.1 General rules
- Pydantic v2, `model_config = ConfigDict(extra="forbid")`.
- All datetimes timezone-aware UTC (`AwareDatetime`), created by a single `utcnow()` helper (patchable in tests).
- Static hard limits in the schema are generous safety nets (e.g. 4 000 chars). The **configurable caps** are
  checked at write time (§5.4, D-013), so historic runs stay loadable after caps change.
- `schema_version = "1.0"` on `LifecycleContext`; export/import rejects unknown major versions.

### 5.2 Models

```python
class StageId(StrEnum):  # order matters: dsl < instance < simulation
    DSL = "dsl"
    INSTANCE = "instance"
    SIMULATION = "simulation"


class StageStatus(StrEnum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    READY_FOR_GATE = "ready_for_gate"
    APPROVED = "approved"
    STALE = "stale"


class ArtifactKind(StrEnum):
    MAL_JSON = "mal_json"
    MAL_SOURCE = "mal_source"
    INSTANCE_MODEL = "instance_model"
    GAP_REPORT = "gap_report"
    SIM_CONFIG = "sim_config"
    SIM_RESULTS = "sim_results"
    METRICS = "metrics"
    ANALYST_REPORT = "analyst_report"
    ATTACHMENT = "attachment"


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class Diagnostic(BaseModel):
    severity: Severity
    code: str  # stable, UPPER_SNAKE, e.g. "MALC_SYNTAX", "CONF_UNKNOWN_TYPE"
    message: str
    location: str | None = None  # e.g. "line 12", "assets[3].type", "inst:web01"


class ValidationResult(BaseModel):
    validator: str  # "malc", "conformance", "sim_config", "dummy" ...
    validator_version: str
    passed: bool  # must equal: no diagnostic with severity=error
    diagnostics: list[Diagnostic]
    checked_artifact_sha256: str
    checked_at: AwareDatetime
    # model_validator: passed == (no error diagnostics)


class AttachmentRef(BaseModel):
    filename: str
    blob_uri: str
    sha256: str
    size_bytes: int
    media_type: str


class UserIntent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    text: str  # verbatim, never edited
    attachments: list[AttachmentRef] = []
    created_at: AwareDatetime


class StageArtifact(BaseModel):
    artifact_id: str  # UUID4
    run_id: str
    stage: StageId
    kind: ArtifactKind
    version: int  # 1.. per (run, stage, kind), assigned by repository
    blob_uri: str
    sha256: str  # hex, 64 chars
    size_bytes: int
    media_type: str
    created_by: Literal["copilot", "human"]
    supersedes: str | None = None  # artifact_id of the previous version
    validation: ValidationResult | None = None
    created_at: AwareDatetime


class DesignDecision(BaseModel):
    decision_id: str  # "D-001" sequential per run
    run_id: str
    stage: StageId
    summary: str
    rationale: str
    assumptions: list[str] = []
    affected_elements: list[str]  # qualified names (§5.3), computed in code, sorted, unique
    origin: Literal["copilot_proposed", "human_directed"]
    rationale_drafted_by_llm: bool = False
    status: Literal["active", "invalidated"] = "active"
    invalidated_by_event: str | None = None
    invalidation_reason: str | None = None
    source_artifact_id: str | None = None
    created_at: AwareDatetime


class OpenQuestion(BaseModel):
    question_id: str  # "Q-001"
    raised_in_stage: StageId
    target_stage: StageId  # must be >= raised_in_stage
    text: str
    status: Literal["open", "resolved"] = "open"
    resolution: str | None = None
    created_at: AwareDatetime


class GlossaryEntry(BaseModel):
    stage: StageId
    element: str  # qualified name
    kind: Literal[
        "asset_type", "attack_step", "defense", "association", "instance_asset", "instance_step", "other"
    ]
    definition: str
    source_artifact_id: str


class StageDigest(BaseModel):
    stage: StageId
    seq: int  # 1.. per stage; re-approval creates a new one
    intent_summary: str
    key_decision_ids: list[str]
    open_question_ids: list[str]
    glossary_elements: list[str]
    based_on_artifact_id: str
    based_on_artifact_sha256: str
    generated_by_model: str
    generated_at: AwareDatetime


class GateAction(StrEnum):
    APPROVE = "approve"
    OVERRIDE = "override"
    REOPEN = "reopen"


class GateEvent(BaseModel):
    event_id: str  # "G-001"
    stage: StageId
    action: GateAction
    actor: str  # user identifier
    comment: str | None = None
    artifact_id: str | None = None  # artifact the decision was about
    invalidated_decision_ids: list[str] = []
    stale_stages: list[StageId] = []
    timestamp: AwareDatetime


class TokenLedgerEntry(BaseModel):
    stage: StageId | None
    purpose: str  # generation, retry, rationale, glossary, digest, report, ...
    model: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int = 0
    latency_ms: int
    attempt: int = 1
    succeeded: bool
    timestamp: AwareDatetime


class LifecycleContext(BaseModel):  # read model = full snapshot of one run
    schema_version: str = "1.0"
    run_id: str
    created_at: AwareDatetime
    user_intent: UserIntent
    stage_status: dict[StageId, StageStatus]
    artifacts: list[StageArtifact]
    decisions: list[DesignDecision]
    open_questions: list[OpenQuestion]
    glossary: list[GlossaryEntry]
    digests: list[StageDigest]
    gate_events: list[GateEvent]
    token_ledger: list[TokenLedgerEntry]
    # helpers (methods, not fields): latest_artifact(stage, kind), active_decisions(stages),
    # current_digest(stage), approved_upstream(stage)
```

### 5.3 IDs and qualified element names (`lco/ids.py`)
- `run_id`, `artifact_id`: UUID4 strings. `decision_id` `D-001`, `question_id` `Q-001`, `event_id` `G-001`:
  sequential per run, assigned by the repository under the run lock (§7.3), zero-padded to 3 digits
  (grows to 4+ automatically).
- Qualified element names (document in the module docstring with examples):

| Element | Format | Example |
|---|---|---|
| asset type | `<Type>` | `Host` |
| attack step | `<Type>.<step>` | `Host.compromise` |
| defense | `<Type>.#<defense>` | `Host.#patched` |
| association | `assoc:<Name>` | `assoc:NetworkAccess` |
| instance asset | `inst:<id>` | `inst:web01` |
| instance step | `inst:<id>.<step>` | `inst:web01.compromise` |

- `matches(a, b) -> bool`: true if `a == b` or one is a prefix of the other at a `.` boundary
  (`Host` ↔ `Host.compromise` match; `Host` ↔ `HostGroup` do not).
- `validate_element_name(s)` used by models and adapters.

### 5.4 Caps (`lco/caps.py`, D-013)
`check_caps(obj, caps: Caps) -> list[Diagnostic]` for `DesignDecision`, `OpenQuestion`, `GlossaryEntry`,
`StageDigest`, `GateEvent`. Repository write methods call it and raise `CapExceeded(diagnostics)`.
The LLM-facing callers (digest writer, WP3+ extractors) call it *before* writing so they can retry with the
diagnostics instead of failing.

---

## 6. Stage adapters (`lco/adapters.py`)

```python
class StageAdapter(Protocol):
    stage: StageId
    primary_kind: ArtifactKind

    def elements(self, artifact_bytes: bytes) -> set[str]: ...  # qualified names in the artifact
    def digest_material(
        self, lco: LifecycleContext, artifact_bytes: bytes
    ) -> str: ...  # compact text for the digest writer
    def render_tier0(self, artifact_bytes: bytes) -> str: ...  # how the artifact appears in prompts


register_adapter(adapter) / get_adapter(stage)
```
Primary kinds: dsl → `mal_source`, instance → `instance_model`, simulation → `sim_config`.
WP2 ships `DummyAdapter` in `tests/` (artifact = JSON list of element names) used by all WP2 tests.

---

## 7. Storage

### 7.1 BlobStore (`storage/base.py`)
```python
class BlobRef(BaseModel):
    uri: str
    sha256: str
    size_bytes: int
    media_type: str


class BlobStore(Protocol):
    def put(self, run_id: str, stage: StageId | None, data: bytes, media_type: str, ext: str) -> BlobRef: ...
    def get(self, uri: str, expected_sha256: str) -> bytes: ...  # raises BlobIntegrityError on mismatch
    def exists(self, uri: str) -> bool: ...
```
- Content-addressed path `runs/{run_id}/{stage or "_run"}/{sha256}.{ext}` → `put` is idempotent.
- `LocalBlobStore` (`file://` URIs under `LOCAL_BLOB_DIR`), `GCSBlobStore` (`gs://` URIs, bucket versioning on,
  `if_generation_match=0` on upload to avoid overwrites, treat "already exists" as success after hash check).

### 7.2 LCORepository (`storage/base.py`)
All methods take `run_id` first. Mutations are only possible through these methods.
```python
class LCORepository(Protocol):
    def create_run(self, intent: UserIntent) -> str
    def get_run(self, run_id: str) -> LifecycleContext
    def lock_run(self, run_id: str) -> ContextManager[None]          # §7.3
    def set_stage_status(self, run_id, stage, status) -> None
    def add_artifact(self, run_id, stage, kind, blob: BlobRef, created_by, supersedes: str | None) -> StageArtifact
    def attach_validation(self, run_id, artifact_id, result: ValidationResult) -> None   # once per artifact
    def add_decision(self, run_id, draft: DecisionDraft) -> DesignDecision               # assigns D-xxx
    def invalidate_decisions(self, run_id, ids: list[str], event_id: str, reason: str) -> None
    def add_open_question(self, run_id, draft: QuestionDraft) -> OpenQuestion
    def resolve_open_question(self, run_id, question_id, resolution: str) -> None
    def replace_glossary(self, run_id, stage, entries: list[GlossaryEntry]) -> None      # whole set per stage
    def add_digest(self, run_id, digest_draft) -> StageDigest                            # assigns seq
    def add_gate_event(self, run_id, draft) -> GateEvent                                 # assigns G-xxx
    def add_ledger_entry(self, run_id, entry: TokenLedgerEntry) -> None
    def list_runs(self, limit: int = 50) -> list[RunSummary]
```
`DecisionDraft`, `QuestionDraft`, `GateEventDraft`, `DigestDraft` are the models without repository-assigned
fields. **Append-only:** there is no method to edit a decision's content, an artifact, a gate event or a
ledger entry. Only `status`/`invalidated_*` of decisions and `status`/`resolution` of questions change.

### 7.3 Concurrency
`lock_run` serialises mutations of one run: in-memory = per-run `threading.RLock`; Postgres = transaction with
`SELECT … FOR UPDATE` on the `runs` row. ID sequences are computed inside the lock. Protocol transitions (§8)
always run inside `lock_run`. Lock nesting within one thread must work (RLock / savepoint).

### 7.4 Export / import (`lco/export.py`)
- `export_run(repo, blob_store, run_id, include_blobs: bool) -> dict` — the `LifecycleContext` JSON plus,
  optionally, base64 blob contents keyed by sha256.
- `import_run(repo, blob_store, data) -> run_id` — preserves all IDs and timestamps; refuses if the run exists.
- Round-trip property: `export(import(export(x))) == export(x)`.

### 7.5 Postgres schema (Alembic migration `0001_initial`)
```
runs              (run_id uuid PK, schema_version text, user_intent jsonb, stage_status jsonb,
                   created_at timestamptz, updated_at timestamptz)
artifacts         (artifact_id uuid PK, run_id FK, stage text, kind text, version int, blob_uri text,
                   sha256 char(64), size_bytes bigint, media_type text, created_by text,
                   supersedes uuid NULL FK, created_at timestamptz,
                   UNIQUE(run_id, stage, kind, version))
validation_results(artifact_id uuid PK FK, passed bool, payload jsonb, checked_at timestamptz)
decisions         (run_id FK, decision_id text, stage text, payload jsonb, status text,
                   invalidated_by_event text NULL, invalidation_reason text NULL, created_at timestamptz,
                   PK(run_id, decision_id))
open_questions    (run_id FK, question_id text, payload jsonb, status text, resolution text NULL,
                   PK(run_id, question_id))
glossary_entries  (run_id FK, stage text, element text, kind text, definition text,
                   source_artifact_id uuid, PK(run_id, stage, element))
digests           (run_id FK, stage text, seq int, payload jsonb, PK(run_id, stage, seq))
gate_events       (run_id FK, event_id text, stage text, action text, payload jsonb, ts timestamptz,
                   PK(run_id, event_id))
token_ledger      (id bigserial PK, run_id FK, stage text NULL, purpose text, model text,
                   input_tokens int, output_tokens int, cached_tokens int, latency_ms int,
                   attempt int, succeeded bool, ts timestamptz)
```
Index on `run_id` everywhere. Add a trigger that rejects `UPDATE` on `decisions.payload`,
`artifacts`, `gate_events`, `token_ledger` (belt and braces for append-only).
The LangGraph checkpointer tables (WP6) will live in the same database, different schema name.

---

## 8. Validated Handoff Protocol (`lco/protocol.py`)

### 8.1 Operations
All operations take `(repo, run_id, …)`, run inside `repo.lock_run(run_id)` and raise
`InvalidTransition(code, message)` on violation.

```python
def start_stage(repo, run_id, stage, actor) -> None
def register_artifact(repo, blobs, run_id, stage, kind, data: bytes, media_type, ext,
                      created_by, supersedes=None) -> StageArtifact
def record_validation(repo, run_id, artifact_id, result: ValidationResult) -> None
def approve(repo, blobs, run_id, stage, actor, comment, digest_writer) -> GateEvent
def regenerate_digest(repo, blobs, run_id, stage, digest_writer) -> StageDigest
def override(repo, run_id, stage, actor, decision_ids: list[str], reason: str) -> GateEvent
def reopen(repo, run_id, stage, actor, reason: str) -> GateEvent
```

### 8.2 Transition table

| Current status | Operation | New status | Preconditions / effects |
|---|---|---|---|
| `not_started`, `stale` | `start_stage` | `in_progress` | stage `dsl`: none. Otherwise previous stage `approved` **and** has a digest whose `based_on_artifact_sha256` equals its latest primary artifact |
| `in_progress` | `register_artifact` | `in_progress` | version auto-incremented; `supersedes` must point to the same stage+kind |
| `ready_for_gate` | `register_artifact` (primary kind) | `in_progress` | a new primary version invalidates readiness |
| `approved` | `register_artifact` | — | **forbidden** (`STAGE_LOCKED`); use `reopen` first |
| `in_progress` | `record_validation` (passed, on latest primary) | `ready_for_gate` | `checked_artifact_sha256 == artifact.sha256` |
| any | `record_validation` (failed, or not latest primary) | unchanged | stored for audit |
| `ready_for_gate` | `approve` | `approved` | latest primary validated & passed; writes `GateEvent(approve)`; then calls the digest writer. If the digest fails, the stage stays `approved` without digest, the error is returned, and `regenerate_digest` must succeed before the next stage can start |
| `ready_for_gate`, `approved` | `override` | `in_progress` | all IDs exist, belong to this stage, are active → set `invalidated`; later stages that are not `not_started` become `stale`; event lists both |
| `approved` | `reopen` | `in_progress` | later stages that are not `not_started` become `stale` |

Error codes: `PREV_STAGE_NOT_APPROVED`, `DIGEST_MISSING`, `DIGEST_OUTDATED`, `STAGE_LOCKED`,
`NO_PRIMARY_ARTIFACT`, `NOT_VALIDATED`, `VALIDATION_FAILED`, `SHA_MISMATCH`, `WRONG_STATUS`,
`UNKNOWN_DECISION`, `DECISION_OTHER_STAGE`, `ALREADY_INVALIDATED`, `SUPERSEDES_MISMATCH`.

### 8.3 Invariants (property-tested)
1. A stage is `approved` only if its latest primary artifact has a passing validation and an `approve` event exists after that artifact's creation.
2. A stage > `dsl` is `in_progress`/`ready_for_gate`/`approved` only if all earlier stages are `approved`.
3. An invalidated decision never becomes active again.
4. Every invalidation is referenced by exactly one `override` event.

---

## 9. Context assembler (`lco/assembler.py`)

```python
class ContextSection(BaseModel):
    name: str; tier: Literal[0, 1, 9]; content: str; est_tokens: int

class AssembledContext(BaseModel):
    target_stage: StageId
    sections: list[ContextSection]
    def render(self) -> str          # "=== <name> ===\n<content>\n" joined in order
    def total_est_tokens(self) -> int

def assemble(lco, blobs, target_stage, task_text: str,
             focus_elements: set[str] | None = None,
             include_current_stage_decisions: bool = True) -> AssembledContext
```

Section order (stable-first, so prefixes are cache-friendly):
1. **Tier 0** — one section per approved upstream stage: `artifact:<stage>` = `adapter.render_tier0(bytes)`
   of the primary artifact the digest is based on. sha256 verified on read.
2. **Tier 1**
   - `user_intent` — verbatim text + attachment filenames.
   - `digest:<stage>` — current digest of each upstream stage (intent summary, open-question texts).
   - `decisions` — all **active** decisions of approved upstream stages (plus current stage if
     `include_current_stage_decisions`), filtered by `focus_elements` with `matches()`; key decisions of the
     digests first, then by ID. Format per decision:
     `D-007 [dsl] summary — rationale (assumptions: …) {elements: Host, Host.compromise}`.
   - `open_questions` — open questions with `target_stage == target_stage`.
   - `glossary` — entries of upstream stages; if `focus_elements` given, only matching ones.
3. **Task** (tier 9) — `task_text`.

Rules: deterministic (sort every list by ID/element), no timestamps in the output, invalidated decisions never
present, empty sections omitted. The system prompt is not part of the assembler; stages own their prompts.

Example output (abridged):
```
=== artifact:dsl ===
#id: "org.example.demo" ...
=== user_intent ===
Model attacks on a small web shop based on the attached CTI report ...
=== digest:dsl ===
The language models phishing-based credential theft ... Open: TTC values are placeholders (Q-002).
=== decisions ===
D-003 [dsl] Credentials are a separate asset — needed to model reuse across hosts (assumptions: ...) {elements: Credentials, assoc:UserCredentials}
=== open_questions ===
Q-002 TTC values are placeholders; revisit in simulation.
=== task ===
Map the following system description to an instance model ...
```

---

## 10. Errors (`errors.py`)
`InvalidTransition(code, message)`, `CapExceeded(diagnostics)`, `BlobIntegrityError`, `RunNotFound`,
`DuplicateRun`, `LLMTransportError`, `LLMOutputError(raw_text, validation_errors)`, `FixtureMissing`.
All carry machine-readable `code` attributes; the API layer (WP3+) maps them to HTTP 409/422/404/502.

---

## 11. Digest writer (`lco/digest.py`)

`DigestWriter(llm: LLMClient, settings).write(lco, blobs, stage) -> DigestDraft`
- Input to the cheap model: user intent, `adapter.digest_material(...)`, the stage's active decisions and open
  questions (IDs + text), the stage's glossary element names.
- Structured output `DigestOutput{intent_summary, key_decision_ids, open_question_ids, glossary_elements}`.
- Deterministic validation: caps; key decisions exist, belong to the stage, are active; questions exist and are
  open; glossary elements exist in the stage glossary. On violation: one retry with the diagnostics appended,
  then raise. No silent truncation.
- `based_on_artifact_*`, `generated_by_model`, `seq` are filled in by code, not the LLM.
- Called only from `approve` / `regenerate_digest`.

---

## 12. LLM layer (`llm/`)

```python
@dataclass(frozen=True)
class CallContext:
    run_id: str | None
    stage: StageId | None
    purpose: str
    attempt: int = 1


@dataclass(frozen=True)
class LLMUsage:
    model: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    latency_ms: int


@dataclass(frozen=True)
class StructuredResult(Generic[T]):
    value: T
    raw_text: str
    usage: LLMUsage


class LLMClient(Protocol):
    def generate_structured(
        self,
        *,
        system: str,
        prompt: str,
        schema: type[T],
        ctx: CallContext,
        model: str | None = None,
        temperature: float | None = None,
    ) -> StructuredResult[T]: ...
    def generate_text(
        self,
        *,
        system: str,
        prompt: str,
        ctx: CallContext,
        model: str | None = None,
        temperature: float | None = None,
    ) -> TextResult: ...
```
- **Sync API** for now (D-012); WP6 runs it in worker threads.
- `GeminiClient`: Vertex AI via ADC/service account (D-005). Schema conversion via `schema_utils.py`
  (legacy helpers moved verbatim + unit tests on the legacy `MALModel` schema output). Transport retries
  (tenacity, exponential backoff + jitter) only for 429 / 5xx / timeouts, max `LLM_TRANSPORT_ATTEMPTS`.
  Output that fails Pydantic validation raises `LLMOutputError` (no transport retry — the stage retry loop
  handles repair). Token counts from the response's usage metadata. Verify the current SDK first (D-005).
- `FakeLLMClient(fixtures_dir | script)`: fixture path
  `<fixtures_dir>/<stage or _run>/<purpose>/<attempt>.json` (structured) or `.txt`; or a scripted queue of
  responses / exceptions. Records every call in `.calls` for assertions. Missing fixture → `FixtureMissing`.
- `RecordingLLMClient(inner, out_dir)`: passes through and writes responses in the fake's fixture layout —
  used to create offline fixtures from real runs.
- `LedgerLLMClient(inner, repo)`: writes one `TokenLedgerEntry` per call, also for failed calls
  (`succeeded=False`). If `ctx.run_id` is `None`, nothing is written.

---

## 13. Tier 2 (optional, `tier2/`)
- Every LLM call made through `LedgerLLMClient` can also store a transcript entry: prompt + response as a blob,
  referenced by a `transcripts` table row `(run_id, stage, seq, purpose, blob_uri, sha256)`.
- `recall_context(run_id, query, k=5) -> list[Snippet]`: lazily builds a per-run FAISS index from transcript
  chunks (embedder behind an `Embedder` protocol; production uses `all-mpnet-base-v2` like the RAG index;
  tests use a hashing fake embedder). Index cached as a blob keyed by the transcript set hash.
- Exposed later as a tool to copilots; never pushed into context automatically.

---

## 14. CLI (`cli.py`, Typer or argparse)
| Command | Purpose |
|---|---|
| `runs create --intent-file f.md [--attach file…]` | create run, print `run_id` |
| `runs show <run_id>` | status per stage, artifacts, decisions (active/invalidated), gate events |
| `runs export <run_id> --out x.json [--with-blobs]` / `runs import x.json` | §7.4 |
| `context <run_id> --stage instance --task "…" [--focus Host,assoc:X]` | print assembled context (debugging) |
| `ledger <run_id> [--csv out.csv]` | token ledger (WP7 instrumentation) |

---

## 15. Milestones

- [x] **M1 Skeleton & tooling.** `pyproject.toml` (uv; deps: pydantic, pydantic-settings, sqlalchemy,
  psycopg[binary], alembic, google-cloud-storage, tenacity; dev: pytest, hypothesis, ruff, mypy), pytest
  markers (`integration`), `Settings`, package layout, `.gitignore` (`.env`, `.data/`), GitHub Actions
  (ruff, mypy, unit tests). Legacy `deployment_folder/` untouched.
  *Verify:* `uv run pytest -m "not integration"` (one smoke test) and `uv run mypy src` pass in CI.
- [x] **M2 Schemas, IDs, caps.** §5 complete. *Tests:* JSON round-trip for every model (hypothesis strategies
  where cheap); `extra` rejected; `UserIntent` frozen; `ValidationResult.passed` consistency;
  `matches()` truth table incl. `Host`/`HostGroup`; `check_caps` per model and setting overrides.
- [x] **M3 Offline storage + adapters + export.** §6, §7.1–7.4 with `InMemoryRepository` and
  `LocalBlobStore`; `DummyAdapter` in tests. *Tests:* blob sha verification and idempotent put; ID sequences;
  append-only (no API to edit, invalidation only changes status); concurrent `add_decision` from threads yields
  unique IDs; export→import→export identical (with and without blobs).
- [x] **M4 Protocol.** §8. *Tests:* one test per row of the transition table and per error code; property test
  (hypothesis stateful machine) for the invariants in §8.3; digest failure path + `regenerate_digest`.
- [x] **M5 Context assembler.** §9 + `context` CLI. *Tests:* byte-identical output on repeated calls and after
  export/import; invalidated decisions absent; focus filtering incl. prefix rule; Tier 0 sha mismatch raises;
  section order fixed; current-stage decisions toggle.
- [x] **M6 LLM layer, ledger, digest.** §11–12. *Tests (offline):* fake fixture lookup and `FixtureMissing`;
  ledger entries for success and failure; digest rejects unknown/invalidated/other-stage IDs and oversize text,
  retries once, then raises; `schema_utils` output for the legacy `MALModel` equals the legacy implementation's
  output (golden file). *Integration:* one structured call against Vertex AI with a 2-field schema; ledger shows
  non-zero tokens.
- [x] **M7 Cloud implementations.** `PostgresRepository` + Alembic `0001_initial` + append-only triggers,
  `GCSBlobStore`. The M3/M4 suites are parametrised over implementations and run as `integration` against a
  local Postgres container (or Cloud SQL via the Auth Proxy) and a test bucket/prefix.
  **Stop and ask first if D-004 is not ACCEPTED.**
- [x] **M8 Walkthrough acceptance test.** `tests/unit/test_walkthrough.py` with `DummyAdapter` + fake LLM:
  create run → start `dsl` → register artifact v1 → failing validation → v2 → passing validation → approve
  (digest) → start `instance` → assemble shows `dsl` artifact, digest, D-001..D-003 → override D-002 at `dsl`
  (instance becomes `stale`, D-002 invalidated) → assemble excludes D-002 → export/import → identical context.
  Same test as `integration` against Postgres/GCS.
- [ ] **M9 Tier 2 (optional, may slip to WP6).** §13.
- [x] **M10 Protocol specification (D2.3).** `docs/protocol.md` for the paper: purpose, LCO structure
  (class diagram as mermaid), state machine (`stateDiagram-v2` derived from §8.2), context tiers with the
  example from §9, invalidation semantics, the invariants of §8.3, and how this maps to RQ2 / evaluation E2.

## 16. Definition of done
M1–M8 and M10 ticked; unit suite green offline in CI; integration suite green against Postgres/GCS/Vertex AI
(or the PR states exactly what could not run and why); a run can be exported and replayed from the LCO alone;
`docs/protocol.md` exists; `spec-reviewer` reports no blocking findings.

## 17. Stop and ask the owner if
- D-004 (storage) is still PROPOSED when you reach M7.
- A cap default makes realistic digests or decisions impossible.
- The Gemini SDK or model availability contradicts D-005.
- Any invariant in §8.3 seems to need weakening.

---

## Implementation status (October 2026)

| Milestone | Status | Where |
|---|---|---|
| M1 | done – uv project, ruff, mypy, pytest markers, GitHub Actions | `pyproject.toml`, `.github/workflows/ci.yml` |
| M2 | done | `lco/models.py`, `lco/ids.py`, `lco/caps.py`, `tests/unit/test_models_ids_caps.py` |
| M3 | done – memory/local document stores, local blob store, export/import | `storage/`, `lco/export.py`, `tests/unit/test_storage.py` |
| M4 | done – one test per row/error code + hypothesis property test of §8.3 | `lco/protocol.py`, `tests/unit/test_protocol*.py` |
| M5 | done (+ `context` CLI) | `lco/assembler.py`, `tests/unit/test_assembler_digest.py` |
| M6 | done offline; live test for Gemini/Claude/OpenAI in `tests/integration/test_live.py` (needs credentials) | `llm/`, `lco/digest.py` |
| M7 | **replaced by D-015**: Cloud Storage document store + blob store instead of Postgres/Alembic; integration test `test_gcs_storage_round_trip` | `storage/gcs.py` |
| M8 | done (offline); the GCS variant is covered by the storage integration test | `tests/unit/test_e2e_and_api.py::test_wp2_walkthrough` |
| M9 | not implemented (optional Tier 2) | – |
| M10 | done | `docs/protocol.md` |

Deviations: `TokenLedgerEntry` has an additional `provider` field (D-016). Postgres schema §7.5 is not used (D-015).
The schema helper is not compared with a legacy golden file because the legacy code is unavailable (D-018); a golden
file of the portable schema is used instead (`tests/unit/golden/malmodel_schema.json`).
