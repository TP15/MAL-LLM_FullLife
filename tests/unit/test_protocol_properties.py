"""WP2 M4: property test - random operation sequences never violate the protocol invariants (§8.3)."""

from __future__ import annotations

import tempfile

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from mal_copilot.config import Settings
from mal_copilot.errors import InvalidTransition
from mal_copilot.lco import protocol
from mal_copilot.lco.adapters import PRIMARY_KIND
from mal_copilot.lco.models import (
    GateAction,
    LifecycleContext,
    QuestionDraft,
    StageId,
    StageStatus,
    UserIntent,
    utcnow,
)
from mal_copilot.storage.local import LocalBlobStore, MemoryDocumentStore
from mal_copilot.storage.repository import LCORepository
from tests.unit.helpers import add_decision, digest_writer, register, validation

OPS = st.lists(
    st.tuples(
        st.sampled_from(
            [
                "start",
                "register",
                "validate_ok",
                "validate_fail",
                "approve",
                "override",
                "reopen",
                "send_back",
                "decide",
                "ask",
            ]
        ),
        st.sampled_from(list(StageId)),
        st.integers(0, 5),
    ),
    max_size=40,
)


def check_invariants(lco: LifecycleContext) -> None:
    for stage in StageId:
        status = lco.status(stage)
        if status == StageStatus.APPROVED:  # invariant 1
            primary = lco.latest_artifact(stage, PRIMARY_KIND[stage])
            assert primary is not None and primary.validation is not None and primary.validation.passed
            assert any(
                e.action == GateAction.APPROVE and e.stage == stage and e.timestamp >= primary.created_at
                for e in lco.gate_events
            )
        if status in (
            StageStatus.IN_PROGRESS,
            StageStatus.READY_FOR_GATE,
            StageStatus.APPROVED,
        ):  # invariant 2
            assert all(lco.status(s) == StageStatus.APPROVED for s in stage.earlier())
    for d in lco.decisions:  # invariant 4
        refs = [
            e
            for e in lco.gate_events
            if e.action == GateAction.OVERRIDE and d.decision_id in e.invalidated_decision_ids
        ]
        assert len(refs) == (1 if d.status == "invalidated" else 0)
        retired = [e for e in lco.gate_events if d.decision_id in e.superseded_decision_ids]  # invariant 5
        assert len(retired) == (1 if d.status == "superseded" else 0)
    for q in lco.open_questions:  # D-039: a superseded question names what superseded it
        assert (q.status == "superseded") == (q.superseded_by is not None)


@pytest.mark.usefixtures("dummy_adapters")
@settings(max_examples=120, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(ops=OPS)
def test_random_operation_sequences_keep_invariants(ops) -> None:
    repo = LCORepository(MemoryDocumentStore())
    blobs = LocalBlobStore(tempfile.mkdtemp())
    cfg = Settings(_env_file=None, llm_provider="fake")  # type: ignore[call-arg]
    run_id = repo.create_run(UserIntent(text="t", created_at=utcnow()))
    invalidated: set[str] = set()
    for op, stage, n in ops:
        lco = repo.get_run(run_id)
        try:
            if op == "start":
                protocol.start_stage(repo, run_id, stage, "u")
            elif op == "register":
                register(repo, blobs, run_id, stage, [f"E{n}"])
            elif op in ("validate_ok", "validate_fail"):
                art = lco.latest_artifact(stage, PRIMARY_KIND[stage])
                if art and art.validation is None:
                    data = blobs.get(art.blob_uri, art.sha256)
                    protocol.record_validation(
                        repo, run_id, art.artifact_id, validation(data, op == "validate_ok")
                    )
            elif op == "approve":
                protocol.approve(repo, blobs, run_id, stage, "u", None, digest_writer(cfg))
            elif op == "override":
                ids = [d.decision_id for d in lco.active_decisions([stage])][:1]
                protocol.override(repo, run_id, stage, "u", ids, "r")
            elif op == "reopen":
                protocol.reopen(repo, run_id, stage, "u", "r")
            elif op == "send_back" and stage.previous() is not None:
                protocol.send_back(repo, blobs, run_id, stage, stage.previous(), "u", "r", b"{}")
            elif op == "ask":
                repo.add_open_question(
                    run_id, QuestionDraft(raised_in_stage=stage, target_stage=StageId.SIMULATION, text="q")
                )
            elif op == "decide":
                add_decision(repo, run_id, stage, ["Host"])
        except InvalidTransition:
            pass
        lco = repo.get_run(run_id)
        check_invariants(lco)
        now_invalid = {d.decision_id for d in lco.decisions if d.status != "active"}
        assert invalidated <= now_invalid  # invariant 3: never re-activated
        invalidated = now_invalid
