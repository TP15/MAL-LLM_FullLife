"""WP2 M2: schemas, identifiers and caps."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from mal_copilot.config import Caps
from mal_copilot.lco.caps import check_caps
from mal_copilot.lco.ids import matches, next_sequential_id, validate_element_name
from mal_copilot.lco.models import (
    DecisionDraft,
    Diagnostic,
    GateAction,
    GateEventDraft,
    GlossaryEntry,
    LifecycleContext,
    QuestionDraft,
    Severity,
    StageId,
    StageStatus,
    UserIntent,
    ValidationResult,
    utcnow,
)


def test_stage_order_and_navigation() -> None:
    assert [s.value for s in StageId] == ["dsl", "instance", "simulation"]
    assert StageId.INSTANCE.previous() == StageId.DSL
    assert StageId.DSL.later() == [StageId.INSTANCE, StageId.SIMULATION]


def test_extra_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        Diagnostic(severity=Severity.ERROR, code="X", message="m", unexpected=1)  # type: ignore[call-arg]


def test_user_intent_is_frozen() -> None:
    intent = UserIntent(text="t", created_at=utcnow())
    with pytest.raises(ValidationError):
        intent.text = "changed"  # type: ignore[misc]


def test_validation_result_passed_must_match_diagnostics() -> None:
    err = Diagnostic(severity=Severity.ERROR, code="E", message="m")
    warn = Diagnostic(severity=Severity.WARNING, code="W", message="m")
    with pytest.raises(ValidationError):
        ValidationResult(
            validator="v",
            validator_version="1",
            passed=True,
            diagnostics=[err],
            checked_artifact_sha256="0" * 64,
            checked_at=utcnow(),
        )
    with pytest.raises(ValidationError):
        ValidationResult(
            validator="v",
            validator_version="1",
            passed=False,
            diagnostics=[warn],
            checked_artifact_sha256="0" * 64,
            checked_at=utcnow(),
        )
    assert ValidationResult.from_diagnostics("v", "1", "0" * 64, [warn]).passed


def test_question_cannot_target_earlier_stage() -> None:
    with pytest.raises(ValidationError):
        QuestionDraft(raised_in_stage=StageId.SIMULATION, target_stage=StageId.DSL, text="q")


@given(text=st.text(max_size=200), stage=st.sampled_from(list(StageId)))
def test_lco_json_round_trip(text: str, stage: StageId) -> None:
    lco = LifecycleContext(
        run_id="r",
        created_at=utcnow(),
        user_intent=UserIntent(text=text, created_at=utcnow()),
        stage_status={s: StageStatus.NOT_STARTED for s in StageId},
        glossary=[
            GlossaryEntry(
                stage=stage, element="Host", kind="asset_type", definition=text, source_artifact_id="a"
            )
        ],
    )
    assert LifecycleContext.model_validate_json(lco.model_dump_json()) == lco


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("Host", "Host", True),
        ("Host", "Host.compromise", True),
        ("Host.compromise", "Host", True),
        ("Host", "HostGroup", False),
        ("Host", "HostGroup.x", False),
        ("inst:web01", "inst:web01.access", True),
        ("inst:web01", "inst:web011", False),
        ("assoc:A", "assoc:AB", False),
    ],
)
def test_matches_truth_table(a: str, b: str, expected: bool) -> None:
    assert matches(a, b) is expected


@pytest.mark.parametrize(
    "name",
    ["Host", "Host.compromise", "Host.#patched", "assoc:NetworkAccess", "inst:web-01", "inst:web01.access"],
)
def test_valid_element_names(name: str) -> None:
    assert validate_element_name(name) == name


@pytest.mark.parametrize("name", ["", "Host.", "assoc:", "inst:", "Host compromise", "a.b.c"])
def test_invalid_element_names(name: str) -> None:
    with pytest.raises(ValueError):
        validate_element_name(name)


def test_sequential_ids_grow_beyond_three_digits() -> None:
    assert next_sequential_id("D", []) == "D-001"
    assert next_sequential_id("D", ["D-009"]) == "D-010"
    assert next_sequential_id("G", ["G-999"]) == "G-1000"


def test_caps_per_model_and_overrides() -> None:
    caps = Caps(
        summary=10,
        rationale=10,
        assumption=5,
        assumptions_count=1,
        question=5,
        glossary_def=5,
        intent_summary=5,
        comment=5,
    )
    decision = DecisionDraft(
        stage=StageId.DSL,
        summary="x" * 11,
        rationale="ok",
        assumptions=["123456", "b"],
        affected_elements=[],
        origin="human_directed",
    )
    codes = [d.location for d in check_caps(decision, caps)]
    assert codes == ["summary", "assumptions[0]", "assumptions"]
    assert check_caps(
        QuestionDraft(raised_in_stage=StageId.DSL, target_stage=StageId.DSL, text="123456"), caps
    )
    assert check_caps(
        GateEventDraft(stage=StageId.DSL, action=GateAction.APPROVE, actor="a", comment="123456"), caps
    )
    assert not check_caps(decision, Caps())  # defaults are generous


def test_bucket_name_accepts_gs_prefix() -> None:
    from mal_copilot.config import Settings

    assert Settings(gcs_bucket=" gs://my-bucket/ ").gcs_bucket == "my-bucket"  # type: ignore[call-arg]
    assert Settings(gcs_bucket="my-bucket").gcs_bucket == "my-bucket"  # type: ignore[call-arg]
