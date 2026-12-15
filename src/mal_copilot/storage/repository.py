"""The LCO repository (WP2 §7.2-7.3).

The repository is the *only* way to mutate a run. Its API is append-only by construction: there is
no method to edit an artifact, the content of a design decision, a gate event or a ledger entry.
The only mutable fields are the ``status``/``invalidated_*``/``superseded_by`` fields of decisions
and the ``status``/``resolution``/``superseded_by``/``proposed_*``/``dismiss*`` fields of open questions.

Persistence
-----------
Each run is one JSON document in a :class:`~mal_copilot.storage.base.DocumentStore` (D-015).
Every mutation loads the document, applies the change and writes it back with an optimistic
concurrency token. Inside a process, :meth:`LCORepository.lock_run` serialises all mutations of
one run (re-entrant, so protocol operations can call several repository methods under one lock);
sequential IDs (``D-001`` ...) are therefore computed race-free.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Literal, TypeVar

from mal_copilot.config import Caps
from mal_copilot.errors import CapExceeded, InvalidTransition, RunDeleteRefused, RunNotFound
from mal_copilot.lco.caps import check_caps, check_image_description, check_resolution
from mal_copilot.lco.ids import new_uuid, next_sequential_id, validate_element_name
from mal_copilot.lco.models import (
    ArtifactKind,
    ContextMode,
    DecisionDraft,
    DesignDecision,
    DigestDraft,
    EvalTag,
    GateEvent,
    GateEventDraft,
    GlossaryEntry,
    ImageDescription,
    ImageDescriptionDraft,
    LifecycleContext,
    OpenQuestion,
    QuestionDraft,
    RunSummary,
    StageArtifact,
    StageDigest,
    StageId,
    StageStatus,
    TokenLedgerEntry,
    UserIntent,
    ValidationResult,
    utcnow,
)
from mal_copilot.lco.origin import current_origin
from mal_copilot.storage.base import BlobRef, BlobStore, DocumentStore

T = TypeVar("T")


class LCORepository:
    def __init__(self, documents: DocumentStore, caps: Caps | None = None) -> None:
        self.documents = documents
        self.caps = caps or Caps()
        self._locks: dict[str, threading.RLock] = {}
        self._locks_guard = threading.Lock()

    # ---- infrastructure ------------------------------------------------------------------------

    @contextmanager
    def lock_run(self, run_id: str) -> Iterator[None]:
        """Serialise mutations of one run within this process (re-entrant)."""
        with self._locks_guard:
            lock = self._locks.setdefault(run_id, threading.RLock())
        with lock:
            yield

    def _load(self, run_id: str) -> tuple[LifecycleContext, str]:
        entry = self.documents.read(run_id)
        if entry is None:
            raise RunNotFound(f"run {run_id} not found")
        text, token = entry
        return LifecycleContext.model_validate_json(text), token

    def _mutate(self, run_id: str, change: Callable[[LifecycleContext], T]) -> T:
        """Load the run, apply ``change`` and write the result back (under the run lock)."""
        with self.lock_run(run_id):
            lco, token = self._load(run_id)
            result = change(lco)
            self.documents.write(run_id, lco.model_dump_json(), expected_token=token)
            return result

    def _check(self, obj: object) -> None:
        from pydantic import BaseModel

        assert isinstance(obj, BaseModel)
        diagnostics = check_caps(obj, self.caps)
        if diagnostics:
            raise CapExceeded(diagnostics)

    # ---- runs ----------------------------------------------------------------------------------

    def create_run(
        self,
        intent: UserIntent,
        run_id: str | None = None,
        name: str | None = None,
        context_mode: ContextMode = "full",
        eval_tag: EvalTag | None = None,
        project_id: str | None = None,
    ) -> str:
        run_id = run_id or new_uuid()
        lco = LifecycleContext(
            run_id=run_id,
            name=name,
            context_mode=context_mode,
            eval_tag=eval_tag,
            project_id=project_id,
            created_at=utcnow(),
            user_intent=intent,
            stage_status={s: StageStatus.NOT_STARTED for s in StageId},
        )
        self.documents.write(run_id, lco.model_dump_json(), expected_token=None)
        return run_id

    def import_run(self, lco: LifecycleContext) -> str:
        """Store a complete LCO as-is (export import, branch runs of D-041)."""
        self.documents.write(lco.run_id, lco.model_dump_json(), expected_token=None)
        return lco.run_id

    def get_run(self, run_id: str) -> LifecycleContext:
        return self._load(run_id)[0]

    def list_runs(self, limit: int | None = 50, project_id: str | None = None) -> list[RunSummary]:
        """Newest first. ``project_id``: only runs of that project; ``""``: only runs without one."""
        summaries = []
        ids = self.documents.list_ids()
        existing = set(ids)
        for run_id in ids:
            lco = self.get_run(run_id)
            if project_id is not None and (lco.project_id or "") != project_id:
                continue
            summaries.append(
                RunSummary(
                    run_id=run_id,
                    name=lco.name,
                    forked_from=lco.forked_from,
                    parent_deleted=lco.forked_from is not None and lco.forked_from.run_id not in existing,
                    eval_tag=lco.eval_tag,
                    project_id=lco.project_id,
                    created_at=lco.created_at,
                    stage_status=lco.stage_status,
                    intent_preview=lco.user_intent.text[:120],
                    total_tokens=sum(t.input_tokens + t.output_tokens for t in lco.token_ledger),
                    last_activity=lco.last_activity(),
                )
            )
        summaries.sort(key=lambda s: s.created_at, reverse=True)
        return summaries if limit is None else summaries[:limit]

    def delete_run(self, run_id: str, blobs: BlobStore, experiment_id: str | None = None) -> None:
        """Delete a run document and its blobs (D-063).

        Branches are not touched: they hold their own copies of every blob (D-041), so they stay
        complete; their ``forked_from`` keeps naming the deleted parent. Runs of an evaluation
        experiment are refused, the experiment's units and scores refer to them; only the deletion
        of that experiment passes its ``experiment_id`` and removes them with it (D-077).
        """
        with self.lock_run(run_id):
            lco = self.get_run(run_id)
            if lco.run_id != run_id:  # never let a crafted id reach the blob folders of another path
                raise RunNotFound(f"run {run_id} not found")
            if lco.eval_tag is not None and lco.eval_tag.experiment_id != experiment_id:
                raise RunDeleteRefused(
                    f"run {run_id} belongs to evaluation experiment {lco.eval_tag.experiment_id}"
                )
            self.documents.delete(run_id)
            blobs.delete_run(run_id)
        with self._locks_guard:
            self._locks.pop(run_id, None)

    def set_project(self, run_id: str, project_id: str | None) -> None:
        """Move a run into a project (or out of every project); the run content is unchanged."""

        def change(lco: LifecycleContext) -> None:
            lco.project_id = project_id

        self._mutate(run_id, change)

    def set_eval_settings(self, run_id: str, context_mode: ContextMode, eval_tag: EvalTag) -> None:
        """Tag a run as an evaluation run and set its context mode (WP7; used for branch runs)."""

        def change(lco: LifecycleContext) -> None:
            lco.context_mode = context_mode
            lco.eval_tag = eval_tag

        self._mutate(run_id, change)

    def set_stage_status(self, run_id: str, stage: StageId, status: StageStatus) -> None:
        def change(lco: LifecycleContext) -> None:
            lco.stage_status[stage] = status

        self._mutate(run_id, change)

    # ---- artifacts -----------------------------------------------------------------------------

    def add_artifact(
        self,
        run_id: str,
        stage: StageId,
        kind: ArtifactKind,
        blob: BlobRef,
        created_by: Literal["copilot", "human"],
        supersedes: str | None = None,
    ) -> StageArtifact:
        def change(lco: LifecycleContext) -> StageArtifact:
            if supersedes is not None:
                previous = lco.artifact(supersedes)
                if previous is None or previous.stage != stage or previous.kind != kind:
                    raise InvalidTransition(
                        "SUPERSEDES_MISMATCH", "supersedes must reference the same stage and kind"
                    )
            latest = lco.latest_artifact(stage, kind)
            artifact = StageArtifact(
                artifact_id=new_uuid(),
                run_id=run_id,
                stage=stage,
                kind=kind,
                version=(latest.version + 1) if latest else 1,
                blob_uri=blob.uri,
                sha256=blob.sha256,
                size_bytes=blob.size_bytes,
                media_type=blob.media_type,
                created_by=created_by,
                supersedes=supersedes,
                created_at=utcnow(),
            )
            lco.artifacts.append(artifact)
            return artifact

        return self._mutate(run_id, change)

    def attach_validation(self, run_id: str, artifact_id: str, result: ValidationResult) -> None:
        def change(lco: LifecycleContext) -> None:
            artifact = lco.artifact(artifact_id)
            if artifact is None:
                raise InvalidTransition("NO_PRIMARY_ARTIFACT", f"unknown artifact {artifact_id}")
            if artifact.validation is not None:
                raise InvalidTransition("WRONG_STATUS", "artifact already carries a validation result")
            if result.checked_artifact_sha256 != artifact.sha256:
                raise InvalidTransition("SHA_MISMATCH", "validation was computed for other content")
            artifact.validation = result

        self._mutate(run_id, change)

    # ---- decisions, questions, glossary ---------------------------------------------------------

    def add_decision(self, run_id: str, draft: DecisionDraft) -> DesignDecision:
        self._check(draft)
        for element in draft.affected_elements:
            validate_element_name(element)

        def change(lco: LifecycleContext) -> DesignDecision:
            decision = DesignDecision(
                **draft.model_dump(exclude={"affected_elements"}),
                affected_elements=sorted(set(draft.affected_elements)),
                decision_id=next_sequential_id("D", [d.decision_id for d in lco.decisions]),
                run_id=run_id,
                created_at=utcnow(),
            )
            lco.decisions.append(decision)
            return decision

        return self._mutate(run_id, change)

    def invalidate_decisions(self, run_id: str, ids: list[str], event_id: str, reason: str) -> None:
        def change(lco: LifecycleContext) -> None:
            for decision_id in ids:
                decision = lco.decision(decision_id)
                if decision is None:
                    raise InvalidTransition("UNKNOWN_DECISION", f"unknown decision {decision_id}")
                if decision.status != "active":
                    raise InvalidTransition("ALREADY_INVALIDATED", f"{decision_id} is {decision.status}")
                decision.status = "invalidated"
                decision.invalidated_by_event = event_id
                decision.invalidation_reason = reason

        self._mutate(run_id, change)

    def supersede_decisions(self, run_id: str, ids: list[str], by: str) -> None:
        """``active -> superseded`` (D-039): the work they describe is being redone."""

        def change(lco: LifecycleContext) -> None:
            for decision_id in ids:
                decision = lco.decision(decision_id)
                if decision is None:
                    raise InvalidTransition("UNKNOWN_DECISION", f"unknown decision {decision_id}")
                if decision.status != "active":
                    raise InvalidTransition("ALREADY_INVALIDATED", f"{decision_id} is {decision.status}")
                decision.status = "superseded"
                decision.superseded_by = by

        self._mutate(run_id, change)

    def supersede_questions(self, run_id: str, ids: list[str], by: str) -> None:
        """``open|resolved -> superseded`` (D-039): the question is about work that was redone or replaced.

        The answer of a resolved question is kept in the document for the audit trail.
        """

        def change(lco: LifecycleContext) -> None:
            for question_id in ids:
                question = lco.question(question_id)
                if question is None:
                    raise InvalidTransition("UNKNOWN_QUESTION", f"unknown question {question_id}")
                if question.status == "superseded":
                    raise InvalidTransition("QUESTION_SUPERSEDED", f"{question_id} is already superseded")
                question.status = "superseded"
                question.superseded_by = by

        self._mutate(run_id, change)

    def propose_resolution(self, run_id: str, question_id: str, text: str, proposed_by: str) -> None:
        """Store a copilot's proposed answer (D-040); the question stays open."""
        text = text.strip()
        diagnostics = check_resolution(text, self.caps)
        if diagnostics:
            raise CapExceeded(diagnostics)

        def change(lco: LifecycleContext) -> None:
            question = lco.question(question_id)
            if question is None:
                raise InvalidTransition("UNKNOWN_QUESTION", f"unknown question {question_id}")
            if question.status != "open":
                raise InvalidTransition("QUESTION_RESOLVED", f"{question_id} is {question.status}")
            question.proposed_resolution = text
            question.proposed_by = proposed_by

        self._mutate(run_id, change)

    def add_open_question(self, run_id: str, draft: QuestionDraft) -> OpenQuestion:
        self._check(draft)

        def change(lco: LifecycleContext) -> OpenQuestion:
            question = OpenQuestion(
                **draft.model_dump(),
                question_id=next_sequential_id("Q", [q.question_id for q in lco.open_questions]),
                created_at=utcnow(),
            )
            lco.open_questions.append(question)
            return question

        return self._mutate(run_id, change)

    def resolve_open_question(
        self, run_id: str, question_id: str, resolution: str, actor: str | None = None
    ) -> OpenQuestion:
        """``open -> resolved`` with the supervisor's answer (once; D-034)."""
        resolution = resolution.strip()
        if not resolution:
            raise InvalidTransition("EMPTY_RESOLUTION", "the answer must not be empty")
        diagnostics = check_resolution(resolution, self.caps)
        if diagnostics:
            raise CapExceeded(diagnostics)

        def change(lco: LifecycleContext) -> OpenQuestion:
            question = next((q for q in lco.open_questions if q.question_id == question_id), None)
            if question is None:
                raise InvalidTransition("UNKNOWN_QUESTION", f"unknown question {question_id}")
            if question.status == "resolved":
                raise InvalidTransition("QUESTION_RESOLVED", f"{question_id} is already answered")
            if question.status == "superseded":
                raise InvalidTransition("QUESTION_SUPERSEDED", f"{question_id} was superseded")
            if question.status == "dismissed":
                raise InvalidTransition("QUESTION_DISMISSED", f"{question_id} was marked as not relevant")
            question.status = "resolved"
            question.resolution = resolution
            question.resolved_by = actor
            question.resolved_at = utcnow()
            return question

        return self._mutate(run_id, change)

    def dismiss_open_question(
        self, run_id: str, question_id: str, actor: str, reason: str | None = None
    ) -> OpenQuestion:
        """``open -> dismissed`` (D-078): the supervisor marks the question as not relevant.

        No copilot sees a dismissed question any more; it stays in the document for the audit trail
        and can be restored. A gap behind a gap question stays in the gap report.
        """
        reason = (reason or "").strip() or None
        if reason:
            diagnostics = check_resolution(reason, self.caps)
            if diagnostics:
                raise CapExceeded(diagnostics)

        def change(lco: LifecycleContext) -> OpenQuestion:
            question = lco.question(question_id)
            if question is None:
                raise InvalidTransition("UNKNOWN_QUESTION", f"unknown question {question_id}")
            if question.status != "open":
                raise InvalidTransition("QUESTION_NOT_OPEN", f"{question_id} is {question.status}")
            question.status = "dismissed"
            question.dismissed_by = actor
            question.dismissed_at = utcnow()
            question.dismissal_reason = reason
            return question

        return self._mutate(run_id, change)

    def restore_open_question(self, run_id: str, question_id: str) -> OpenQuestion:
        """``dismissed -> open`` (D-078): undo a dismissal; the question reaches the copilots again."""

        def change(lco: LifecycleContext) -> OpenQuestion:
            question = lco.question(question_id)
            if question is None:
                raise InvalidTransition("UNKNOWN_QUESTION", f"unknown question {question_id}")
            if question.status != "dismissed":
                raise InvalidTransition("QUESTION_NOT_DISMISSED", f"{question_id} is {question.status}")
            question.status = "open"
            question.dismissed_by = question.dismissed_at = question.dismissal_reason = None
            return question

        return self._mutate(run_id, change)

    def add_image_description(self, run_id: str, draft: ImageDescriptionDraft) -> ImageDescription:
        """Append a description of an uploaded image; a correction names the one it supersedes."""
        diagnostics = check_image_description(draft.text, self.caps)
        if diagnostics:
            raise CapExceeded(diagnostics)
        if not draft.text.strip():
            raise InvalidTransition("EMPTY_DESCRIPTION", "the image description must not be empty")

        def change(lco: LifecycleContext) -> ImageDescription:
            if draft.supersedes is not None:
                previous = lco.image_description(draft.supersedes)
                if previous is None or previous.sha256 != draft.sha256 or previous.stage != draft.stage:
                    raise InvalidTransition("UNKNOWN_IMAGE", f"unknown image description {draft.supersedes}")
            description = ImageDescription(
                **draft.model_dump(),
                image_id=next_sequential_id("IMG", [i.image_id for i in lco.image_descriptions]),
                created_at=utcnow(),
            )
            lco.image_descriptions.append(description)
            return description

        return self._mutate(run_id, change)

    def replace_glossary(self, run_id: str, stage: StageId, entries: list[GlossaryEntry]) -> None:
        for entry in entries:
            self._check(entry)
            validate_element_name(entry.element)
            if entry.stage != stage:
                raise ValueError("glossary entry belongs to another stage")

        def change(lco: LifecycleContext) -> None:
            lco.glossary = [g for g in lco.glossary if g.stage != stage] + sorted(
                entries, key=lambda g: g.element
            )

        self._mutate(run_id, change)

    # ---- digests, gate events, ledger -----------------------------------------------------------

    def add_digest(self, run_id: str, draft: DigestDraft) -> StageDigest:
        self._check(draft)

        def change(lco: LifecycleContext) -> StageDigest:
            current = lco.current_digest(draft.stage)
            digest = StageDigest(
                **draft.model_dump(), seq=(current.seq + 1) if current else 1, generated_at=utcnow()
            )
            lco.digests.append(digest)
            return digest

        return self._mutate(run_id, change)

    def add_gate_event(self, run_id: str, draft: GateEventDraft) -> GateEvent:
        self._check(draft)

        def change(lco: LifecycleContext) -> GateEvent:
            event = GateEvent(
                **(draft.model_dump() | {"origin": draft.origin or current_origin()}),
                event_id=next_sequential_id("G", [e.event_id for e in lco.gate_events]),
                timestamp=utcnow(),
            )
            lco.gate_events.append(event)
            return event

        return self._mutate(run_id, change)

    def add_ledger_entry(self, run_id: str, entry: TokenLedgerEntry) -> None:
        self._mutate(run_id, lambda lco: lco.token_ledger.append(entry))
