"""Common plumbing of the three stage services.

A stage service bundles the dependencies every copilot needs (repository, blob store, LLM client,
settings) and implements the parts of the stage life cycle that are identical for all stages:
storing artifact versions through the protocol, recording validation results, persisting decision
and question drafts, and the gate operations (approve / override / reopen).
"""

from __future__ import annotations

from mal_copilot.config import Settings
from mal_copilot.lco import protocol
from mal_copilot.lco.digest import DigestWriter
from mal_copilot.lco.models import (
    ArtifactKind,
    CreatedBy,
    DecisionDraft,
    DesignDecision,
    GateEvent,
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

    def override(self, run_id: str, actor: str, decision_ids: list[str], reason: str) -> GateEvent:
        return protocol.override(self.repo, run_id, self.stage, actor, decision_ids, reason)

    def reopen(self, run_id: str, actor: str, reason: str) -> GateEvent:
        return protocol.reopen(self.repo, run_id, self.stage, actor, reason)
