"""WP2 M4: one test per transition-table row and per error code of the handoff protocol."""

from __future__ import annotations

import pytest

from mal_copilot.errors import InvalidTransition, LLMOutputError
from mal_copilot.lco import protocol
from mal_copilot.lco.digest import DigestWriter
from mal_copilot.lco.models import ArtifactKind, StageId, StageStatus
from mal_copilot.llm.fake import FakeLLMClient
from tests.unit.helpers import (
    add_decision,
    approve,
    artifact_bytes,
    make_ready,
    register,
    validation,
)

pytestmark = pytest.mark.usefixtures("dummy_adapters")
DSL, INST, SIM = StageId.DSL, StageId.INSTANCE, StageId.SIMULATION


def status(repo, run_id, stage):
    return repo.get_run(run_id).status(stage)


def code_of(exc_info) -> str:
    return exc_info.value.code


def test_start_dsl_from_not_started(repo, run_id) -> None:
    protocol.start_stage(repo, run_id, DSL, "u")
    assert status(repo, run_id, DSL) == StageStatus.IN_PROGRESS


def test_start_requires_previous_stage_approved(repo, run_id) -> None:
    with pytest.raises(InvalidTransition) as e:
        protocol.start_stage(repo, run_id, INST, "u")
    assert code_of(e) == "PREV_STAGE_NOT_APPROVED"


def test_start_twice_is_wrong_status(repo, run_id) -> None:
    protocol.start_stage(repo, run_id, DSL, "u")
    with pytest.raises(InvalidTransition) as e:
        protocol.start_stage(repo, run_id, DSL, "u")
    assert code_of(e) == "WRONG_STATUS"


def test_register_increments_version_and_checks_supersedes(repo, blobs, run_id) -> None:
    protocol.start_stage(repo, run_id, DSL, "u")
    v1 = register(repo, blobs, run_id, DSL, ["Host"])
    v2 = protocol.register_artifact(
        repo,
        blobs,
        run_id,
        DSL,
        ArtifactKind.MAL_SOURCE,
        b'["A"]',
        "application/json",
        "json",
        "copilot",
        supersedes=v1.artifact_id,
    )
    assert (v1.version, v2.version) == (1, 2)
    with pytest.raises(InvalidTransition) as e:
        protocol.register_artifact(
            repo,
            blobs,
            run_id,
            DSL,
            ArtifactKind.MAL_JSON,
            b"{}",
            "application/json",
            "json",
            "copilot",
            supersedes=v1.artifact_id,
        )
    assert code_of(e) == "SUPERSEDES_MISMATCH"


def test_passing_validation_makes_ready_and_new_primary_voids_readiness(repo, blobs, run_id) -> None:
    make_ready(repo, blobs, run_id, DSL, ["Host"])
    assert status(repo, run_id, DSL) == StageStatus.READY_FOR_GATE
    register(repo, blobs, run_id, DSL, ["Host", "Net"])
    assert status(repo, run_id, DSL) == StageStatus.IN_PROGRESS


def test_failing_validation_is_stored_but_status_unchanged(repo, blobs, run_id) -> None:
    protocol.start_stage(repo, run_id, DSL, "u")
    artifact = register(repo, blobs, run_id, DSL, ["Host"])
    protocol.record_validation(
        repo, run_id, artifact.artifact_id, validation(artifact_bytes(["Host"]), False)
    )
    assert status(repo, run_id, DSL) == StageStatus.IN_PROGRESS
    stored = repo.get_run(run_id).artifact(artifact.artifact_id)
    assert stored is not None and stored.validation is not None and not stored.validation.passed


def test_validation_of_older_version_does_not_make_ready(repo, blobs, run_id) -> None:
    protocol.start_stage(repo, run_id, DSL, "u")
    old = register(repo, blobs, run_id, DSL, ["A"])
    register(repo, blobs, run_id, DSL, ["B"])
    protocol.record_validation(repo, run_id, old.artifact_id, validation(artifact_bytes(["A"])))
    assert status(repo, run_id, DSL) == StageStatus.IN_PROGRESS


def test_validation_sha_mismatch(repo, blobs, run_id) -> None:
    protocol.start_stage(repo, run_id, DSL, "u")
    artifact = register(repo, blobs, run_id, DSL, ["A"])
    with pytest.raises(InvalidTransition) as e:
        protocol.record_validation(repo, run_id, artifact.artifact_id, validation(b"other"))
    assert code_of(e) == "SHA_MISMATCH"


def test_approve_requires_ready(repo, blobs, settings, run_id) -> None:
    protocol.start_stage(repo, run_id, DSL, "u")
    register(repo, blobs, run_id, DSL, ["A"])
    with pytest.raises(InvalidTransition) as e:
        approve(repo, blobs, settings, run_id, DSL)
    assert code_of(e) == "WRONG_STATUS"


def test_approve_writes_event_digest_and_locks_stage(repo, blobs, settings, run_id) -> None:
    artifact = make_ready(repo, blobs, run_id, DSL, ["Host"])
    approve(repo, blobs, settings, run_id, DSL)
    lco = repo.get_run(run_id)
    assert lco.status(DSL) == StageStatus.APPROVED
    assert lco.gate_events[-1].action == "approve" and lco.gate_events[-1].artifact_id == artifact.artifact_id
    digest = lco.current_digest(DSL)
    assert digest is not None and digest.based_on_artifact_sha256 == artifact.sha256
    with pytest.raises(InvalidTransition) as e:
        register(repo, blobs, run_id, DSL, ["X"])
    assert code_of(e) == "STAGE_LOCKED"


def test_digest_failure_keeps_stage_approved_and_blocks_next_stage(repo, blobs, settings, run_id) -> None:
    make_ready(repo, blobs, run_id, DSL, ["Host"])
    bad = {
        "intent_summary": "x",
        "key_decision_ids": ["D-099"],
        "open_question_ids": [],
        "glossary_elements": [],
    }
    with pytest.raises(LLMOutputError):
        protocol.approve(
            repo, blobs, run_id, DSL, "u", None, DigestWriter(FakeLLMClient(script=[bad, bad]), settings)
        )
    assert status(repo, run_id, DSL) == StageStatus.APPROVED
    with pytest.raises(InvalidTransition) as e:
        protocol.start_stage(repo, run_id, INST, "u")
    assert code_of(e) == "DIGEST_MISSING"
    good = {**bad, "key_decision_ids": []}
    protocol.regenerate_digest(repo, blobs, run_id, DSL, DigestWriter(FakeLLMClient(script=[good]), settings))
    protocol.start_stage(repo, run_id, INST, "u")
    assert status(repo, run_id, INST) == StageStatus.IN_PROGRESS


def test_digest_outdated_after_reopen_and_new_version(repo, blobs, settings, run_id) -> None:
    make_ready(repo, blobs, run_id, DSL, ["Host"])
    approve(repo, blobs, settings, run_id, DSL)
    protocol.reopen(repo, run_id, DSL, "u", "more work")
    make_ready(repo, blobs, run_id, DSL, ["Host", "Net"])
    # Approve without the digest writer succeeding is impossible; simulate by approving manually:
    repo.set_stage_status(run_id, DSL, StageStatus.APPROVED)
    with pytest.raises(InvalidTransition) as e:
        protocol.start_stage(repo, run_id, INST, "u")
    assert code_of(e) == "DIGEST_OUTDATED"


def test_override_invalidates_named_decisions_and_marks_later_stale(repo, blobs, settings, run_id) -> None:
    make_ready(repo, blobs, run_id, DSL, ["Host"])
    d1 = add_decision(repo, run_id, DSL, ["Host"])
    d2 = add_decision(repo, run_id, DSL, ["Host"])
    approve(repo, blobs, settings, run_id, DSL)
    protocol.start_stage(repo, run_id, INST, "u")
    event = protocol.override(repo, run_id, DSL, "u", [d2], "wrong assumption")
    lco = repo.get_run(run_id)
    assert event.invalidated_decision_ids == [d2] and event.stale_stages == [INST]
    assert (
        lco.decision(d2).status == "invalidated" and lco.decision(d2).invalidated_by_event == event.event_id
    )
    assert lco.decision(d1).status == "active"  # D-002: no cascade
    assert lco.status(DSL) == StageStatus.IN_PROGRESS and lco.status(INST) == StageStatus.STALE


@pytest.mark.parametrize(
    ("ids", "code"),
    [
        (["D-404"], "UNKNOWN_DECISION"),
        (["OTHER"], "DECISION_OTHER_STAGE"),
        (["TWICE"], "ALREADY_INVALIDATED"),
    ],
)
def test_override_errors(repo, blobs, settings, run_id, ids, code) -> None:
    make_ready(repo, blobs, run_id, DSL, ["Host"])
    own = add_decision(repo, run_id, DSL, ["Host"])
    other = add_decision(repo, run_id, INST, ["inst:a"])
    approve(repo, blobs, settings, run_id, DSL)
    if ids == ["OTHER"]:
        ids = [other]
    if ids == ["TWICE"]:
        protocol.override(repo, run_id, DSL, "u", [own], "r")
        make_ready(repo, blobs, run_id, DSL, ["Host", "B"])
        ids = [own]
    with pytest.raises(InvalidTransition) as e:
        protocol.override(repo, run_id, DSL, "u", ids, "r")
    assert code_of(e) == code


def test_reopen_only_from_approved(repo, blobs, settings, run_id) -> None:
    make_ready(repo, blobs, run_id, DSL, ["Host"])
    with pytest.raises(InvalidTransition):
        protocol.reopen(repo, run_id, DSL, "u", "r")
    approve(repo, blobs, settings, run_id, DSL)
    protocol.reopen(repo, run_id, DSL, "u", "r")
    assert status(repo, run_id, DSL) == StageStatus.IN_PROGRESS


def test_stale_stage_can_restart_after_reapproval(repo, blobs, settings, run_id) -> None:
    make_ready(repo, blobs, run_id, DSL, ["Host"])
    approve(repo, blobs, settings, run_id, DSL)
    protocol.start_stage(repo, run_id, INST, "u")
    protocol.reopen(repo, run_id, DSL, "u", "r")
    assert status(repo, run_id, INST) == StageStatus.STALE
    with pytest.raises(InvalidTransition):
        protocol.start_stage(repo, run_id, INST, "u")
    make_ready(repo, blobs, run_id, DSL, ["Host", "Net"])
    approve(repo, blobs, settings, run_id, DSL)
    protocol.start_stage(repo, run_id, INST, "u")
    assert status(repo, run_id, INST) == StageStatus.IN_PROGRESS


def test_not_validated_and_failed_validation_block_approve(repo, blobs, settings, run_id) -> None:
    make_ready(repo, blobs, run_id, DSL, ["Host"])
    # Force the inconsistent states the protocol must still reject.
    artifact = register(repo, blobs, run_id, DSL, ["Host", "X"])
    repo.set_stage_status(run_id, DSL, StageStatus.READY_FOR_GATE)
    with pytest.raises(InvalidTransition) as e:
        approve(repo, blobs, settings, run_id, DSL)
    assert code_of(e) == "NOT_VALIDATED"
    protocol.record_validation(
        repo, run_id, artifact.artifact_id, validation(artifact_bytes(["Host", "X"]), False)
    )
    with pytest.raises(InvalidTransition) as e:
        approve(repo, blobs, settings, run_id, DSL)
    assert code_of(e) == "VALIDATION_FAILED"


def test_no_primary_artifact(repo, run_id) -> None:
    protocol.start_stage(repo, run_id, DSL, "u")
    repo.set_stage_status(run_id, DSL, StageStatus.READY_FOR_GATE)
    with pytest.raises(InvalidTransition) as e:
        protocol.override(repo, run_id, DSL, "u", [], "r")
    assert code_of(e) == "NO_PRIMARY_ARTIFACT"


def test_every_error_code_is_documented() -> None:
    import inspect

    source = inspect.getsource(protocol) + inspect.getsource(
        __import__("mal_copilot.storage.repository").storage.repository
    )
    for code in protocol.ERROR_CODES:
        assert f'"{code}"' in source
