"""The Validated Handoff Protocol (WP2 §8).

A state machine on top of the LCO that governs when an artifact may cross a stage boundary.

Transition table (current status -> operation -> new status)::

    not_started|stale  start_stage                 -> in_progress
    in_progress        register_artifact           -> in_progress
    ready_for_gate     register_artifact(primary)  -> in_progress   (new version voids readiness)
    approved           register_artifact           -> forbidden     (STAGE_LOCKED; reopen first)
    approved           register_artifact(derived)  -> approved       (D-020: simulation output, report)
    in_progress        record_validation(pass)     -> ready_for_gate
    any                record_validation(fail)     -> unchanged      (stored for audit)
    ready_for_gate     approve                     -> approved       (+ digest)
    ready_for_gate|approved  override              -> in_progress    (named decisions invalidated,
                                                                      later stages -> stale)
    approved           reopen                      -> in_progress    (later stages -> stale)
    approved           send_back(from later stage) -> in_progress    (later stages -> stale,
                                                                      + change_request artifact)

Going back (override, reopen, send_back) retires the work of every later stage that was started
(D-039): the stage becomes ``stale``, its active decisions and open questions become ``superseded``
(listed in the gate event), and its glossary is cleared. Artifacts, digests, resolved questions and
the gate log stay as the audit trail. Earlier stages and the reopened stage itself are untouched,
except for the decisions an override names. To keep a run as it is, branch it instead
(:mod:`mal_copilot.lco.branch`, D-041) and go back in the branch.

Invariants (property-tested in ``tests/unit/test_protocol_properties.py``):

1. A stage is ``approved`` only if its latest primary artifact has a passing validation and an
   ``approve`` event exists after that artifact's creation.
2. A stage after ``dsl`` is in progress, ready or approved only if all earlier stages are approved.
3. An invalidated or superseded decision never becomes active again.
4. Every invalidation is referenced by exactly one ``override`` event.
5. Every superseded decision is referenced by exactly one gate event (D-039).

All operations run under :meth:`LCORepository.lock_run` and raise
:class:`~mal_copilot.errors.InvalidTransition` with a stable error code on violation.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from mal_copilot.errors import InvalidTransition
from mal_copilot.lco.adapters import DERIVED_KINDS, PRIMARY_KIND
from mal_copilot.lco.models import (
    ArtifactKind,
    GateAction,
    GateEvent,
    GateEventDraft,
    LifecycleContext,
    StageArtifact,
    StageDigest,
    StageId,
    StageStatus,
    ValidationResult,
)

if TYPE_CHECKING:
    from mal_copilot.lco.digest import DigestWriter
    from mal_copilot.storage.base import BlobStore
    from mal_copilot.storage.repository import LCORepository

ERROR_CODES = (
    "PREV_STAGE_NOT_APPROVED",
    "DIGEST_MISSING",
    "DIGEST_OUTDATED",
    "STAGE_LOCKED",
    "NO_PRIMARY_ARTIFACT",
    "NOT_VALIDATED",
    "VALIDATION_FAILED",
    "SHA_MISMATCH",
    "WRONG_STATUS",
    "UNKNOWN_DECISION",
    "DECISION_OTHER_STAGE",
    "ALREADY_INVALIDATED",
    "SUPERSEDES_MISMATCH",
    "SEND_BACK_DIRECTION",
)


def _require_status(lco: LifecycleContext, stage: StageId, allowed: set[StageStatus]) -> None:
    status = lco.status(stage)
    if status not in allowed:
        expected = ", ".join(sorted(s.value for s in allowed))
        raise InvalidTransition(
            "WRONG_STATUS", f"stage {stage.value} is {status.value}; expected one of: {expected}"
        )


def _primary(lco: LifecycleContext, stage: StageId) -> StageArtifact:
    artifact = lco.latest_artifact(stage, PRIMARY_KIND[stage])
    if artifact is None:
        raise InvalidTransition("NO_PRIMARY_ARTIFACT", f"stage {stage.value} has no primary artifact")
    return artifact


def _sorted_ids(ids: list[str]) -> list[str]:
    return sorted(ids, key=lambda i: int(i.split("-", 1)[1]))


def later_work(lco: LifecycleContext, stage: StageId) -> tuple[list[StageId], list[str], list[str]]:
    """What going back to ``stage`` retires (D-039): stale stages, decisions and open questions."""
    stale = [s for s in stage.later() if lco.status(s) != StageStatus.NOT_STARTED]
    decisions = [d.decision_id for d in lco.decisions if d.stage in stale and d.status == "active"]
    questions = [
        q.question_id for q in lco.open_questions if q.raised_in_stage in stale and q.status == "open"
    ]
    return stale, _sorted_ids(decisions), _sorted_ids(questions)


def _go_back(repo: LCORepository, lco: LifecycleContext, draft: GateEventDraft) -> GateEvent:
    """Record the event, retire the work of the later stages and reopen ``draft.stage``."""
    stale, decisions, questions = later_work(lco, draft.stage)
    event = repo.add_gate_event(
        lco.run_id,
        draft.model_copy(
            update={
                "stale_stages": stale,
                "superseded_decision_ids": decisions,
                "superseded_question_ids": questions,
            }
        ),
    )
    if draft.invalidated_decision_ids:
        repo.invalidate_decisions(
            lco.run_id, draft.invalidated_decision_ids, event.event_id, draft.comment or ""
        )
    if decisions:
        repo.supersede_decisions(lco.run_id, decisions, event.event_id)
    if questions:
        repo.supersede_questions(lco.run_id, questions, event.event_id)
    for s in stale:
        repo.set_stage_status(lco.run_id, s, StageStatus.STALE)
        repo.replace_glossary(lco.run_id, s, [])  # it described the work that is now outdated
    repo.set_stage_status(lco.run_id, draft.stage, StageStatus.IN_PROGRESS)
    return event


# ---- operations ---------------------------------------------------------------------------------


def start_stage(repo: LCORepository, run_id: str, stage: StageId, actor: str) -> None:
    """Begin (or restart after ``stale``) a stage. Requires an approved, digested predecessor."""
    with repo.lock_run(run_id):
        lco = repo.get_run(run_id)
        _require_status(lco, stage, {StageStatus.NOT_STARTED, StageStatus.STALE})
        previous = stage.previous()
        if previous is not None:
            if lco.status(previous) != StageStatus.APPROVED:
                raise InvalidTransition(
                    "PREV_STAGE_NOT_APPROVED", f"stage {previous.value} must be approved first"
                )
            digest = lco.current_digest(previous)
            if digest is None:
                raise InvalidTransition("DIGEST_MISSING", f"stage {previous.value} has no digest")
            if digest.based_on_artifact_sha256 != _primary(lco, previous).sha256:
                raise InvalidTransition(
                    "DIGEST_OUTDATED", f"digest of {previous.value} is not based on its latest artifact"
                )
        repo.set_stage_status(run_id, stage, StageStatus.IN_PROGRESS)


def register_artifact(
    repo: LCORepository,
    blobs: BlobStore,
    run_id: str,
    stage: StageId,
    kind: ArtifactKind,
    data: bytes,
    media_type: str,
    ext: str,
    created_by: Literal["copilot", "human"],
    supersedes: str | None = None,
) -> StageArtifact:
    """Store ``data`` as a new artifact version of ``stage``."""
    with repo.lock_run(run_id):
        lco = repo.get_run(run_id)
        status = lco.status(stage)
        if status == StageStatus.APPROVED and kind in DERIVED_KINDS[stage]:
            # Derived output of the approved primary artifact (D-020) - the status is unchanged.
            blob = blobs.put(run_id, stage, data, media_type, ext)
            return repo.add_artifact(run_id, stage, kind, blob, created_by, supersedes)
        if status == StageStatus.APPROVED:
            raise InvalidTransition("STAGE_LOCKED", f"stage {stage.value} is approved; reopen it first")
        _require_status(lco, stage, {StageStatus.IN_PROGRESS, StageStatus.READY_FOR_GATE})
        blob = blobs.put(run_id, stage, data, media_type, ext)
        artifact = repo.add_artifact(run_id, stage, kind, blob, created_by, supersedes)
        if status == StageStatus.READY_FOR_GATE and kind == PRIMARY_KIND[stage]:
            repo.set_stage_status(run_id, stage, StageStatus.IN_PROGRESS)
        return artifact


def record_validation(repo: LCORepository, run_id: str, artifact_id: str, result: ValidationResult) -> None:
    """Attach a validator result. A pass on the latest primary artifact makes the stage ready."""
    with repo.lock_run(run_id):
        repo.attach_validation(run_id, artifact_id, result)
        lco = repo.get_run(run_id)
        artifact = lco.artifact(artifact_id)
        assert artifact is not None
        stage = artifact.stage
        is_latest_primary = (
            artifact.kind == PRIMARY_KIND[stage] and _primary(lco, stage).artifact_id == artifact.artifact_id
        )
        if result.passed and is_latest_primary and lco.status(stage) == StageStatus.IN_PROGRESS:
            repo.set_stage_status(run_id, stage, StageStatus.READY_FOR_GATE)


def approve(
    repo: LCORepository,
    blobs: BlobStore,
    run_id: str,
    stage: StageId,
    actor: str,
    comment: str | None,
    digest_writer: DigestWriter,
) -> GateEvent:
    """Human approval at the gate. Afterwards the digest of the stage is generated.

    If the digest generation fails, the stage stays ``approved`` without a digest and the error is
    re-raised; :func:`regenerate_digest` must succeed before the next stage can start.
    """
    with repo.lock_run(run_id):
        lco = repo.get_run(run_id)
        _require_status(lco, stage, {StageStatus.READY_FOR_GATE})
        artifact = _primary(lco, stage)
        if artifact.validation is None:
            raise InvalidTransition("NOT_VALIDATED", "latest primary artifact is not validated")
        if not artifact.validation.passed:
            raise InvalidTransition("VALIDATION_FAILED", "latest primary artifact failed validation")
        event = repo.add_gate_event(
            run_id,
            GateEventDraft(
                stage=stage,
                action=GateAction.APPROVE,
                actor=actor,
                comment=comment,
                artifact_id=artifact.artifact_id,
            ),
        )
        repo.set_stage_status(run_id, stage, StageStatus.APPROVED)
    regenerate_digest(repo, blobs, run_id, stage, digest_writer)
    return event


def regenerate_digest(
    repo: LCORepository,
    blobs: BlobStore,
    run_id: str,
    stage: StageId,
    digest_writer: DigestWriter,
) -> StageDigest:
    with repo.lock_run(run_id):
        lco = repo.get_run(run_id)
        _require_status(lco, stage, {StageStatus.APPROVED})
    draft = digest_writer.write(lco, blobs, stage)  # may raise; the stage then stays undigested
    return repo.add_digest(run_id, draft)


def override(
    repo: LCORepository,
    run_id: str,
    stage: StageId,
    actor: str,
    decision_ids: list[str],
    reason: str,
) -> GateEvent:
    """Reject named design decisions of ``stage`` (D-002: no cascade) and reopen the stage."""
    with repo.lock_run(run_id):
        lco = repo.get_run(run_id)
        _require_status(lco, stage, {StageStatus.READY_FOR_GATE, StageStatus.APPROVED})
        for decision_id in decision_ids:
            decision = lco.decision(decision_id)
            if decision is None:
                raise InvalidTransition("UNKNOWN_DECISION", f"unknown decision {decision_id}")
            if decision.stage != stage:
                raise InvalidTransition("DECISION_OTHER_STAGE", f"{decision_id} belongs to {decision.stage}")
            if decision.status != "active":
                raise InvalidTransition("ALREADY_INVALIDATED", f"{decision_id} is {decision.status}")
        return _go_back(
            repo,
            lco,
            GateEventDraft(
                stage=stage,
                action=GateAction.OVERRIDE,
                actor=actor,
                comment=reason,
                artifact_id=_primary(lco, stage).artifact_id,
                invalidated_decision_ids=sorted(decision_ids),
            ),
        )


def require_reopenable(lco: LifecycleContext, stage: StageId) -> None:
    """Raise unless :func:`reopen` is possible (checked before a branch run is created)."""
    _require_status(lco, stage, {StageStatus.APPROVED})


def reopen(repo: LCORepository, run_id: str, stage: StageId, actor: str, reason: str) -> GateEvent:
    """Reopen an approved stage for further work; the work of later stages is retired (D-039)."""
    with repo.lock_run(run_id):
        lco = repo.get_run(run_id)
        _require_status(lco, stage, {StageStatus.APPROVED})
        return _go_back(
            repo, lco, GateEventDraft(stage=stage, action=GateAction.REOPEN, actor=actor, comment=reason)
        )


def require_send_back(
    lco: LifecycleContext, source_stage: StageId, stage: StageId, in_branch: bool = False
) -> None:
    """Raise unless findings of ``source_stage`` can be sent back to ``stage`` (D-040).

    ``in_branch``: the run is a fresh branch, in which the later stage has not started (its
    findings come from the parent run).
    """
    if stage.order >= source_stage.order:
        raise InvalidTransition(
            "SEND_BACK_DIRECTION", f"findings of {source_stage.value} can only go to an earlier stage"
        )
    _require_status(lco, stage, {StageStatus.APPROVED, StageStatus.IN_PROGRESS, StageStatus.READY_FOR_GATE})
    if not in_branch and lco.status(source_stage) == StageStatus.NOT_STARTED:
        raise InvalidTransition("WRONG_STATUS", f"stage {source_stage.value} has not started")


def send_back(
    repo: LCORepository,
    blobs: BlobStore,
    run_id: str,
    source_stage: StageId,
    stage: StageId,
    actor: str,
    reason: str,
    change_request: bytes,
    in_branch: bool = False,
) -> tuple[GateEvent, StageArtifact]:
    """Send findings of ``source_stage`` back to the earlier ``stage`` (D-040).

    ``stage`` is reopened if it is approved (later work is retired as for :func:`reopen`); if it is
    already in progress the findings are simply added. The findings are stored as a
    ``change_request`` artifact of ``stage`` and referenced by a ``send_back`` gate event. Nothing
    is regenerated here: the copilot of ``stage`` works on the request afterwards, and its result
    has to pass the gate of ``stage`` again. ``in_branch``: the findings come from the parent of a
    branch run, in which ``source_stage`` has not started (D-041).
    """
    with repo.lock_run(run_id):
        lco = repo.get_run(run_id)
        require_send_back(lco, source_stage, stage, in_branch=in_branch)
        draft = GateEventDraft(
            stage=stage, action=GateAction.SEND_BACK, actor=actor, comment=reason, source_stage=source_stage
        )
        if lco.status(stage) == StageStatus.APPROVED:
            event = _go_back(repo, lco, draft)
        else:  # already reopened: later stages are stale and their work was retired then
            event = repo.add_gate_event(run_id, draft)
        previous = lco.latest_artifact(stage, ArtifactKind.CHANGE_REQUEST)
        artifact = register_artifact(
            repo,
            blobs,
            run_id,
            stage,
            ArtifactKind.CHANGE_REQUEST,
            change_request,
            "application/json",
            "json",
            "human",
            previous.artifact_id if previous else None,
        )
        return event, artifact


# ---- read model for the gate panel (UI spec §7) ------------------------------------------------


def gate_conditions(lco: LifecycleContext, stage: StageId) -> dict[str, object]:
    """The crossing conditions of ``stage`` as a checklist, computed from the protocol rules.

    Each condition is ``{id, label, status, required, reason}`` with ``status`` one of ``ok``,
    ``fail``, ``warn``, ``pending``. ``approve`` is possible exactly when the stage is
    ``ready_for_gate`` and no required condition fails - the same checks :func:`approve` makes.
    """
    status = lco.status(stage)
    conditions: list[dict[str, object]] = []

    def add(cid: str, label: str, state: str, reason: str = "", required: bool = True) -> None:
        conditions.append(
            {"id": cid, "label": label, "status": state, "required": required, "reason": reason}
        )

    previous = stage.previous()
    if previous is not None:
        ok = lco.status(previous) == StageStatus.APPROVED
        add(
            "previous_approved",
            f"Stage {previous.value} approved",
            "ok" if ok else "fail",
            "" if ok else f"Gate of stage {previous.value} not approved yet",
        )
    artifact = lco.latest_artifact(stage, PRIMARY_KIND[stage])
    if artifact is None:
        add("artifact", "Primary artifact exists", "fail", "Nothing generated yet")
    else:
        result = artifact.validation
        if result is None:
            add("validated", f"Latest artifact v{artifact.version} validated", "fail", "Not validated")
        else:
            validator = f"{result.validator} {result.validator_version}"
            label = f"Latest artifact v{artifact.version} validated by {validator}"
            errors = sum(1 for d in result.diagnostics if d.severity == "error")
            add(
                "validated",
                label,
                "ok" if result.passed else "fail",
                "" if result.passed else f"Validation failed ({errors} errors)",
            )
            bound = result.checked_artifact_sha256 == artifact.sha256
            add(
                "hash_bound",
                "Validation bound to the artifact hash",
                "ok" if bound else "fail",
                "" if bound else "The validation result belongs to other content",
            )
    passed = artifact is not None and artifact.validation is not None and artifact.validation.passed
    if status == StageStatus.IN_PROGRESS and passed:
        add(
            "ready",
            "Stage is ready for the gate",
            "fail",
            "The stage was reopened or overridden: create a new version (generate, refine or edit)",
        )
    if status == StageStatus.STALE:
        add(
            "not_stale",
            "Stage is up to date",
            "fail",
            "An upstream stage was reopened: regenerate this stage",
        )
    later = stage.later()
    open_next = [q for q in lco.open_questions if q.status == "open" and q.target_stage in later]
    open_here = [q for q in lco.open_questions if q.status == "open" and q.target_stage == stage]
    if open_here:
        add(
            "questions_here",
            f"{len(open_here)} open question(s) targeted at this stage",
            "warn",
            ", ".join(q.question_id for q in open_here),
            required=False,
        )
    if open_next:
        add(
            "questions_next",
            f"{len(open_next)} open question(s) for later stages",
            "warn",
            ", ".join(q.question_id for q in open_next),
            required=False,
        )
    digest = lco.current_digest(stage)
    if status == StageStatus.APPROVED:
        if digest is None:
            add(
                "digest",
                "Digest generated",
                "fail",
                "Digest generation failed: regenerate it",
                required=False,
            )
        else:
            add("digest", "Digest generated", "ok", required=False)
    else:
        add("digest", "Digest will be generated after approval", "pending", required=False)

    blocking = [c for c in conditions if c["required"] and c["status"] == "fail"]
    active = [d for d in lco.decisions if d.stage == stage and d.status == "active"]
    stale_on_change, retired_decisions, retired_questions = later_work(lco, stage)
    return {
        "stage": stage.value,
        "status": status.value,
        "artifact": artifact.model_dump(mode="json") if artifact else None,
        "conditions": conditions,
        "can_approve": status == StageStatus.READY_FOR_GATE and not blocking,
        "can_override": status in (StageStatus.READY_FOR_GATE, StageStatus.APPROVED) and bool(active),
        "can_reopen": status == StageStatus.APPROVED,
        "can_regenerate_digest": status == StageStatus.APPROVED,
        "active_decision_ids": [d.decision_id for d in active],
        "stale_on_override_or_reopen": [s.value for s in stale_on_change],
        "superseded_on_override_or_reopen": {
            "decision_ids": retired_decisions,
            "question_ids": retired_questions,
        },
        "digest": digest.model_dump(mode="json") if digest else None,
    }
