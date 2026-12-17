"""Schemas of the Lifecycle Context Object (LCO), WP2 §5.

The LCO is the single structured memory of a lifecycle run. It holds

* the validated artifacts of each stage (by reference + sha256; content lives in blob storage),
* the design decisions that shaped them (rationale, assumptions, affected elements),
* the original user intent (verbatim, immutable),
* open questions handed to later stages, a glossary and one digest per approved stage,
* an audit trail of gate events and a token ledger.

All models forbid unknown fields. Static length limits are generous safety nets only; the
configurable caps are checked at write time (:mod:`mal_copilot.lco.caps`, D-013), so that historic
runs remain loadable after a cap changes.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = "1.0"
_HARD_TEXT = 4000  # static safety net, not the configurable cap


def utcnow() -> datetime:
    """Single source of timestamps (patchable in tests)."""
    return datetime.now(UTC)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------------------------------
# Enumerations
# --------------------------------------------------------------------------------------------------


CreatedBy = Literal["copilot", "human"]

#: Which context sections the assembler gives downstream copilots (D-045). ``full`` is the normal
#: behaviour; the other modes exist for the evaluation ablation only (B-ADH, D-079).
ContextMode = Literal["full", "artifact_only", "no_decisions"]


class StageId(StrEnum):
    """The three lifecycle stages. Declaration order is the lifecycle order."""

    DSL = "dsl"
    INSTANCE = "instance"
    SIMULATION = "simulation"

    @property
    def order(self) -> int:
        return list(StageId).index(self)

    def previous(self) -> StageId | None:
        return list(StageId)[self.order - 1] if self.order > 0 else None

    def later(self) -> list[StageId]:
        return list(StageId)[self.order + 1 :]

    def earlier(self) -> list[StageId]:
        return list(StageId)[: self.order]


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
    CHANGE_REQUEST = "change_request"  # findings of a later stage sent back to this stage (D-040)


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class GateAction(StrEnum):
    APPROVE = "approve"
    OVERRIDE = "override"
    REOPEN = "reopen"
    SEND_BACK = "send_back"  # reopen because of findings of a later stage (D-040)


# --------------------------------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------------------------------


class Diagnostic(_Model):
    """One finding of a deterministic validator."""

    severity: Severity
    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$")  # stable, e.g. MALC_SYNTAX
    message: str
    location: str | None = None  # e.g. "line 12", "assets[3].type", "inst:web01"

    def render(self) -> str:
        loc = f" ({self.location})" if self.location else ""
        return f"[{self.severity.value}] {self.code}{loc}: {self.message}"


class ValidationResult(_Model):
    """Outcome of an independent, deterministic validator for one artifact version."""

    validator: str
    validator_version: str
    passed: bool
    diagnostics: list[Diagnostic]
    checked_artifact_sha256: str
    checked_at: AwareDatetime

    @model_validator(mode="after")
    def _passed_is_consistent(self) -> ValidationResult:
        has_error = any(d.severity == Severity.ERROR for d in self.diagnostics)
        if self.passed == has_error:
            raise ValueError("passed must be True exactly when no diagnostic has severity 'error'")
        return self

    @classmethod
    def from_diagnostics(
        cls, validator: str, version: str, sha256: str, diagnostics: list[Diagnostic]
    ) -> ValidationResult:
        return cls(
            validator=validator,
            validator_version=version,
            passed=not any(d.severity == Severity.ERROR for d in diagnostics),
            diagnostics=diagnostics,
            checked_artifact_sha256=sha256,
            checked_at=utcnow(),
        )

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == Severity.ERROR]


# --------------------------------------------------------------------------------------------------
# Run content
# --------------------------------------------------------------------------------------------------


class AttachmentRef(_Model):
    filename: str
    blob_uri: str
    sha256: str
    size_bytes: int
    media_type: str


class ImageDescriptionDraft(_Model):
    """Text that stands for an uploaded image (D-037). Copilots only ever see this text."""

    stage: StageId  # the stage whose input the image belongs to
    filename: str
    media_type: str
    blob_uri: str
    sha256: str
    size_bytes: int
    text: str = Field(max_length=_HARD_TEXT * 5)
    created_by: CreatedBy  # copilot = vision model, human = correction by the supervisor
    actor: str | None = None
    provider: str | None = None
    model: str | None = None
    supersedes: str | None = None  # image_id of the description this one corrects


class ImageDescription(ImageDescriptionDraft):
    image_id: str  # "IMG-001"
    created_at: AwareDatetime


class BaseLanguageFile(_Model):
    """One ``.mal`` file of an imported base language, as fetched (content in blob storage)."""

    path: str  # path inside the source repository, e.g. "src/main/mal/coreLang.mal"
    blob_uri: str
    sha256: str
    size_bytes: int


class BaseLanguageRef(_Model):
    """An existing MAL language that the stage-1 language extends (D-042).

    The files are stored verbatim; ``flattened_*`` is the single-file form (includes resolved,
    defines removed) that the transpiler appends to every generated language. It is validated with
    the stage-1 compiler when imported.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_url: str  # as given by the user
    repository: str  # "owner/name"
    ref: str  # branch, tag or commit as resolved
    commit_sha: str | None = None  # resolved commit, if the GitHub API was reachable
    entry_path: str  # file whose includes were followed, e.g. "src/main/mal/main.mal"
    language_id: str
    version: str
    files: list[BaseLanguageFile]
    flattened_blob_uri: str
    flattened_sha256: str
    asset_count: int
    association_count: int
    imported_at: AwareDatetime


class UserIntent(_Model):
    """The original request of the user. Verbatim and immutable."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str
    attachments: list[AttachmentRef] = []
    #: Existing MAL language the stage-1 language is built on (D-042); ``None`` = from scratch.
    base_language: BaseLanguageRef | None = None
    created_at: AwareDatetime


class StageArtifact(_Model):
    artifact_id: str
    run_id: str
    stage: StageId
    kind: ArtifactKind
    version: int = Field(ge=1)
    blob_uri: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int
    media_type: str
    created_by: Literal["copilot", "human"]
    supersedes: str | None = None
    validation: ValidationResult | None = None
    created_at: AwareDatetime


class DecisionDraft(_Model):
    """A design decision before the repository assigned its ID."""

    stage: StageId
    summary: str = Field(max_length=_HARD_TEXT)
    rationale: str = Field(max_length=_HARD_TEXT)
    assumptions: list[str] = []
    affected_elements: list[str]
    origin: Literal["copilot_proposed", "human_directed"]
    rationale_drafted_by_llm: bool = False
    source_artifact_id: str | None = None


DecisionStatus = Literal["active", "invalidated", "superseded"]


class DesignDecision(DecisionDraft):
    decision_id: str  # "D-001", sequential per run
    run_id: str
    #: ``invalidated`` - rejected by a gate override (D-002); ``superseded`` - the stage was sent
    #: back to work because an earlier stage changed, so the decision describes outdated work (D-039).
    status: DecisionStatus = "active"
    invalidated_by_event: str | None = None
    invalidation_reason: str | None = None
    superseded_by: str | None = None  # gate event id (D-039)
    created_at: AwareDatetime


class QuestionDraft(_Model):
    raised_in_stage: StageId
    target_stage: StageId
    text: str = Field(max_length=_HARD_TEXT)
    #: Stable key of what the question is about, computed by code (e.g. ``gap:c-firewall`` for a gap
    #: of the instance model), so a later version can retire or keep the question (D-039).
    about: str | None = None
    source_artifact_id: str | None = None

    @model_validator(mode="after")
    def _target_not_earlier(self) -> QuestionDraft:
        if self.target_stage.order < self.raised_in_stage.order:
            raise ValueError("target_stage must not precede raised_in_stage")
        return self


QuestionStatus = Literal["open", "resolved", "superseded", "dismissed"]


class OpenQuestion(QuestionDraft):
    question_id: str  # "Q-001"
    #: ``superseded`` - the work that raised the question was redone or replaced (D-039).
    #: ``dismissed`` - the supervisor marked it as not relevant; no copilot sees it (D-078).
    status: QuestionStatus = "open"
    resolution: str | None = Field(default=None, max_length=_HARD_TEXT)
    resolved_by: str | None = None  # the supervisor who answered (D-034)
    resolved_at: AwareDatetime | None = None
    superseded_by: str | None = None  # gate event id or artifact id (D-039)
    dismissed_by: str | None = None  # the supervisor who marked it as not relevant (D-078)
    dismissed_at: AwareDatetime | None = None
    dismissal_reason: str | None = Field(default=None, max_length=_HARD_TEXT)
    #: An answer the copilot proposes after a change (D-040). Never an answer by itself: only the
    #: supervisor resolves a question, possibly by accepting this text.
    proposed_resolution: str | None = Field(default=None, max_length=_HARD_TEXT)
    proposed_by: str | None = None  # the model that proposed it
    created_at: AwareDatetime


GlossaryKind = Literal[
    "asset_type", "attack_step", "defense", "association", "instance_asset", "instance_step", "other"
]


class GlossaryEntry(_Model):
    stage: StageId
    element: str
    kind: GlossaryKind
    definition: str = Field(max_length=_HARD_TEXT)
    source_artifact_id: str


class DigestDraft(_Model):
    stage: StageId
    intent_summary: str = Field(max_length=_HARD_TEXT)
    key_decision_ids: list[str]
    open_question_ids: list[str]
    glossary_elements: list[str]
    based_on_artifact_id: str
    based_on_artifact_sha256: str
    generated_by_model: str


class StageDigest(DigestDraft):
    seq: int = Field(ge=1)  # 1.. per stage; re-approval creates a new digest
    generated_at: AwareDatetime


class GateEventDraft(_Model):
    stage: StageId
    action: GateAction
    actor: str
    comment: str | None = Field(default=None, max_length=_HARD_TEXT)
    artifact_id: str | None = None
    invalidated_decision_ids: list[str] = []
    stale_stages: list[StageId] = []
    #: Work of the stale stages that this event retired (D-039).
    superseded_decision_ids: list[str] = []
    superseded_question_ids: list[str] = []
    source_stage: StageId | None = None  # send_back: the stage whose findings were sent back
    #: Code path that produced the event (D-062): api, cli or eval; ``None`` for events before D-062.
    origin: Literal["api", "cli", "eval"] | None = None


class GateEvent(GateEventDraft):
    event_id: str  # "G-001"
    timestamp: AwareDatetime


class TokenLedgerEntry(_Model):
    stage: StageId | None
    purpose: str  # generation, retry, rationale, glossary, digest, report, ...
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int = 0
    latency_ms: int
    attempt: int = 1
    succeeded: bool
    timestamp: AwareDatetime
    #: the call as sent and answered (system prompt, prompt, schema, answer) as a blob (D-050)
    call_blob_uri: str | None = None
    call_sha256: str | None = None


class ForkOrigin(_Model):
    """Where a branch run came from (D-041). The parent run is never changed by branching."""

    run_id: str
    run_name: str | None = None
    stage: StageId  # the stage that is reworked in the branch; earlier stages are copied as they are
    actor: str
    reason: str = Field(max_length=_HARD_TEXT)
    created_at: AwareDatetime


class EvalTag(_Model):
    """Marks a run created by an evaluation experiment (WP7 FR-27)."""

    experiment_id: str
    case_id: str
    condition_id: str
    repetition: int = Field(ge=1)
    unit_id: str


class RunSummary(_Model):
    run_id: str
    name: str | None = None
    forked_from: ForkOrigin | None = None
    #: The parent named in ``forked_from`` was deleted (D-063); the branch itself is complete.
    parent_deleted: bool = False
    eval_tag: EvalTag | None = None
    project_id: str | None = None
    created_at: AwareDatetime
    stage_status: dict[StageId, StageStatus]
    intent_preview: str
    total_tokens: int = 0
    last_activity: AwareDatetime | None = None


# --------------------------------------------------------------------------------------------------
# The LCO read model
# --------------------------------------------------------------------------------------------------


class LifecycleContext(_Model):
    """Full snapshot of one lifecycle run (the LCO)."""

    schema_version: str = SCHEMA_VERSION
    run_id: str
    name: str | None = None  # display name chosen in the UI (D-031); not part of any context
    created_at: AwareDatetime
    user_intent: UserIntent
    stage_status: dict[StageId, StageStatus]
    artifacts: list[StageArtifact] = []
    decisions: list[DesignDecision] = []
    open_questions: list[OpenQuestion] = []
    glossary: list[GlossaryEntry] = []
    digests: list[StageDigest] = []
    gate_events: list[GateEvent] = []
    token_ledger: list[TokenLedgerEntry] = []
    image_descriptions: list[ImageDescription] = []  # D-037
    forked_from: ForkOrigin | None = None  # D-041
    context_mode: ContextMode = "full"  # D-045: evaluation ablation only
    eval_tag: EvalTag | None = None  # WP7: run created by an evaluation experiment
    project_id: str | None = None  # D-049: organisational only; never part of a copilot context

    # ---- helpers -------------------------------------------------------------------------------

    def last_activity(self) -> AwareDatetime:
        """Time of the latest recorded change (artifact, gate event, digest, ledger entry)."""
        times = [self.created_at]
        times += [a.created_at for a in self.artifacts] + [e.timestamp for e in self.gate_events]
        times += [d.generated_at for d in self.digests] + [t.timestamp for t in self.token_ledger]
        times += [i.created_at for i in self.image_descriptions]
        return max(times)

    def image_description(self, image_id: str) -> ImageDescription | None:
        return next((i for i in self.image_descriptions if i.image_id == image_id), None)

    def current_image_description(self, stage: StageId, sha256: str) -> ImageDescription | None:
        """The latest description (a correction supersedes the model's text) of an image in ``stage``."""
        candidates = [i for i in self.image_descriptions if i.stage == stage and i.sha256 == sha256]
        return candidates[-1] if candidates else None

    def status(self, stage: StageId) -> StageStatus:
        return self.stage_status.get(stage, StageStatus.NOT_STARTED)

    def artifact(self, artifact_id: str) -> StageArtifact | None:
        return next((a for a in self.artifacts if a.artifact_id == artifact_id), None)

    def latest_artifact(self, stage: StageId, kind: ArtifactKind) -> StageArtifact | None:
        candidates = [a for a in self.artifacts if a.stage == stage and a.kind == kind]
        return max(candidates, key=lambda a: a.version) if candidates else None

    def decision(self, decision_id: str) -> DesignDecision | None:
        return next((d for d in self.decisions if d.decision_id == decision_id), None)

    def active_decisions(self, stages: list[StageId] | None = None) -> list[DesignDecision]:
        return sorted(
            (d for d in self.decisions if d.status == "active" and (stages is None or d.stage in stages)),
            key=lambda d: _id_number(d.decision_id),
        )

    def question(self, question_id: str) -> OpenQuestion | None:
        return next((q for q in self.open_questions if q.question_id == question_id), None)

    def current_digest(self, stage: StageId) -> StageDigest | None:
        candidates = [d for d in self.digests if d.stage == stage]
        return max(candidates, key=lambda d: d.seq) if candidates else None

    def approved_upstream(self, stage: StageId) -> list[StageId]:
        return [s for s in stage.earlier() if self.status(s) == StageStatus.APPROVED]

    def glossary_for(self, stage: StageId) -> list[GlossaryEntry]:
        return sorted((g for g in self.glossary if g.stage == stage), key=lambda g: g.element)


def _id_number(identifier: str) -> int:
    """``"D-012"`` -> ``12`` (used for stable numeric ordering)."""
    return int(identifier.split("-", 1)[1])
