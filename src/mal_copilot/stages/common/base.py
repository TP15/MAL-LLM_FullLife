"""Common plumbing of the three stage services.

A stage service bundles the dependencies every copilot needs (repository, blob store, LLM client,
settings) and implements the parts of the stage life cycle that are identical for all stages:
storing artifact versions through the protocol, recording validation results, persisting decision
and question drafts, and the gate operations (approve / override / reopen).
"""

from __future__ import annotations

from mal_copilot.config import Settings
from mal_copilot.errors import InvalidTransition
from mal_copilot.lco import protocol
from mal_copilot.lco.adapters import PRIMARY_KIND
from mal_copilot.lco.digest import DigestWriter
from mal_copilot.lco.models import (
    ArtifactKind,
    CreatedBy,
    DecisionDraft,
    DesignDecision,
    Diagnostic,
    GateEvent,
    ImageDescription,
    ImageDescriptionDraft,
    LifecycleContext,
    OpenQuestion,
    QuestionDraft,
    StageArtifact,
    StageDigest,
    StageId,
    StageStatus,
    ValidationResult,
)
from mal_copilot.llm.base import LLMClient
from mal_copilot.stages.common import images
from mal_copilot.stages.common.rationale import draft_rationale
from mal_copilot.stages.common.results import StageRunResult
from mal_copilot.storage.base import BlobStore
from mal_copilot.storage.repository import LCORepository


class StageService:
    stage: StageId

    def __init__(self, repo: LCORepository, blobs: BlobStore, llm: LLMClient, settings: Settings) -> None:
        self.repo = repo
        self.blobs = blobs
        self.llm = llm
        self.settings = settings

    # ---- helpers -----------------------------------------------------------------------------

    def lco(self, run_id: str) -> LifecycleContext:
        return self.repo.get_run(run_id)

    def ensure_started(self, run_id: str, actor: str) -> None:
        """Start the stage if it is not started (or stale); continue if already in progress."""
        status = self.lco(run_id).status(self.stage)
        if status in (StageStatus.NOT_STARTED, StageStatus.STALE):
            protocol.start_stage(self.repo, run_id, self.stage, actor)

    def store(
        self,
        run_id: str,
        kind: ArtifactKind,
        data: bytes,
        media_type: str,
        ext: str,
        created_by: CreatedBy = "copilot",
        supersedes: str | None = None,
    ) -> StageArtifact:
        return protocol.register_artifact(
            self.repo, self.blobs, run_id, self.stage, kind, data, media_type, ext, created_by, supersedes
        )

    def store_version(
        self,
        run_id: str,
        kind: ArtifactKind,
        data: bytes,
        media_type: str,
        ext: str,
        created_by: CreatedBy = "copilot",
    ) -> StageArtifact:
        """Store a new version of ``kind``; it supersedes the latest version of that kind (if any)."""
        previous = self.latest(run_id, kind)
        return self.store(
            run_id, kind, data, media_type, ext, created_by, previous.artifact_id if previous else None
        )

    def primary_artifact_id(self, run_id: str) -> str | None:
        primary = self.latest(run_id, PRIMARY_KIND[self.stage])
        return primary.artifact_id if primary else None

    def result(
        self,
        run_id: str,
        passed: bool,
        attempts: int,
        diagnostics: list[Diagnostic],
        decisions: list[DesignDecision] | None = None,
        questions: list[OpenQuestion] | None = None,
        message: str = "",
    ) -> StageRunResult:
        """Outcome of a copilot operation, pointing at the stage's latest primary artifact."""
        lco = self.lco(run_id)
        primary = lco.latest_artifact(self.stage, PRIMARY_KIND[self.stage])
        return StageRunResult(
            run_id=run_id,
            stage=self.stage,
            status=lco.status(self.stage),
            passed=passed,
            attempts=attempts,
            primary_artifact_id=primary.artifact_id if primary else None,
            diagnostics=diagnostics,
            decision_ids=[d.decision_id for d in decisions or []],
            question_ids=[q.question_id for q in questions or []],
            message=message,
        )

    def record_human_edit(
        self,
        run_id: str,
        *,
        actor: str,
        affected: list[str],
        noun: str,
        rationale: str | None,
        change_description: str | None,
    ) -> list[DesignDecision]:
        """One human-directed decision for a manual edit (nothing if no element changed).

        Without a rationale from the human, the light model drafts one from ``change_description`` (marked
        ``rationale_drafted_by_llm``); with ``change_description=None`` the decision says so instead.
        """
        if not affected:
            return []
        drafted, assumptions = False, []
        if not rationale and change_description is not None:
            draft = draft_rationale(
                self.llm,
                self.settings,
                run_id=run_id,
                stage=self.stage,
                change_description=change_description,
            )
            rationale, assumptions, drafted = draft.rationale, draft.assumptions, True
        decisions, _ = self.persist_rationale(
            run_id,
            [
                DecisionDraft(
                    stage=self.stage,
                    summary=f"Manual edit by {actor} ({len(affected)} {noun})"[:200],
                    rationale=rationale or "No rationale given.",
                    assumptions=assumptions,
                    affected_elements=affected,
                    origin="human_directed",
                    rationale_drafted_by_llm=drafted,
                    source_artifact_id=self.primary_artifact_id(run_id),
                )
            ],
            [],
        )
        return decisions

    def record(self, run_id: str, artifact: StageArtifact, result: ValidationResult) -> None:
        protocol.record_validation(self.repo, run_id, artifact.artifact_id, result)

    def read(self, artifact: StageArtifact) -> bytes:
        return self.blobs.get(artifact.blob_uri, artifact.sha256)

    def latest(self, run_id: str, kind: ArtifactKind, stage: StageId | None = None) -> StageArtifact | None:
        return self.lco(run_id).latest_artifact(stage or self.stage, kind)

    def persist_rationale(
        self, run_id: str, decisions: list[DecisionDraft], questions: list[QuestionDraft]
    ) -> tuple[list[DesignDecision], list[OpenQuestion]]:
        stored_d = [self.repo.add_decision(run_id, d) for d in decisions]
        stored_q = [self.repo.add_open_question(run_id, q) for q in questions]
        return stored_d, stored_q

    # ---- gate --------------------------------------------------------------------------------

    def before_approve(self, run_id: str) -> None:
        """Hook: e.g. build the glossary of the final artifact before the digest is written."""

    def approve(self, run_id: str, actor: str, comment: str | None = None) -> GateEvent:
        if self.lco(run_id).status(self.stage) == StageStatus.READY_FOR_GATE:
            self.before_approve(run_id)  # otherwise the protocol raises the precise error code
        return protocol.approve(
            self.repo, self.blobs, run_id, self.stage, actor, comment, DigestWriter(self.llm, self.settings)
        )

    def regenerate_digest(self, run_id: str) -> StageDigest:
        """Retry the digest of an approved stage (after a failed digest call, UI spec §7)."""
        return protocol.regenerate_digest(
            self.repo, self.blobs, run_id, self.stage, DigestWriter(self.llm, self.settings)
        )

    # ---- images (D-037) -------------------------------------------------------------------------

    def describe_image(self, run_id: str, filename: str, data: bytes) -> ImageDescription:
        """Store an uploaded image and its description by the vision model (reused if known)."""
        media_type = images.check_image(filename, data, self.settings)
        ref = self.blobs.put(run_id, self.stage, data, media_type, images.EXTENSIONS[media_type])
        known = self.lco(run_id).current_image_description(self.stage, ref.sha256)
        if known is not None:  # same image again: no second LLM call, the reviewed text stays
            return known
        result = images.describe_image(
            self.llm,
            self.settings,
            run_id=run_id,
            stage=self.stage,
            filename=filename,
            data=data,
            media_type=media_type,
        )
        return self.repo.add_image_description(
            run_id,
            ImageDescriptionDraft(
                stage=self.stage,
                filename=filename,
                media_type=media_type,
                blob_uri=ref.uri,
                sha256=ref.sha256,
                size_bytes=ref.size_bytes,
                text=result.text,
                created_by="copilot",
                provider=result.usage.provider,
                model=result.usage.model,
            ),
        )

    def correct_image_description(
        self, run_id: str, image_id: str, text: str, actor: str
    ) -> ImageDescription:
        """The supervisor's correction; it supersedes the description ``image_id``."""
        previous = self.lco(run_id).image_description(image_id)
        if previous is None or previous.stage != self.stage:
            raise InvalidTransition("UNKNOWN_IMAGE", f"unknown image description {image_id}")
        return self.repo.add_image_description(
            run_id,
            ImageDescriptionDraft(
                **previous.model_dump(
                    include={"stage", "filename", "media_type", "blob_uri", "sha256", "size_bytes"}
                ),
                text=text.strip(),
                created_by="human",
                actor=actor,
                supersedes=image_id,
            ),
        )

    def override(self, run_id: str, actor: str, decision_ids: list[str], reason: str) -> GateEvent:
        return protocol.override(self.repo, run_id, self.stage, actor, decision_ids, reason)

    def reopen(self, run_id: str, actor: str, reason: str) -> GateEvent:
        return protocol.reopen(self.repo, run_id, self.stage, actor, reason)
