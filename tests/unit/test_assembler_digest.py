"""WP2 M5/M6: context assembler and digest writer."""

from __future__ import annotations

import pytest

from mal_copilot.errors import BlobIntegrityError, CapExceeded, InvalidTransition, LLMOutputError
from mal_copilot.lco import protocol
from mal_copilot.lco.assembler import assemble
from mal_copilot.lco.digest import DigestWriter
from mal_copilot.lco.export import export_run, import_run
from mal_copilot.lco.models import GlossaryEntry, QuestionDraft, StageId, StageStatus
from mal_copilot.llm.fake import FakeLLMClient
from mal_copilot.storage.local import MemoryDocumentStore
from mal_copilot.storage.repository import LCORepository
from tests.unit.helpers import add_decision, approve, make_ready

pytestmark = pytest.mark.usefixtures("dummy_adapters")
DSL, INST = StageId.DSL, StageId.INSTANCE


@pytest.fixture
def approved_dsl(repo, blobs, settings, run_id):
    make_ready(repo, blobs, run_id, DSL, ["Host", "Host.access", "assoc:NetworkAccess"])
    d1 = add_decision(repo, run_id, DSL, ["Host"], "Host is abstract")
    d2 = add_decision(repo, run_id, DSL, ["assoc:NetworkAccess"], "Networks are explicit")
    d3 = add_decision(repo, run_id, DSL, ["Credentials"], "Credentials separate")
    repo.add_open_question(run_id, QuestionDraft(raised_in_stage=DSL, target_stage=INST, text="Which hosts?"))
    repo.replace_glossary(
        run_id,
        DSL,
        [
            GlossaryEntry(
                stage=DSL, element="Host", kind="asset_type", definition="A computer", source_artifact_id="x"
            ),
            GlossaryEntry(
                stage=DSL,
                element="assoc:NetworkAccess",
                kind="association",
                definition="net",
                source_artifact_id="x",
            ),
        ],
    )
    approve(repo, blobs, settings, run_id, DSL, key_ids=[d3])
    protocol.start_stage(repo, run_id, INST, "u")
    return d1, d2, d3


def test_sections_order_and_content(repo, blobs, run_id, approved_dsl) -> None:
    ctx = assemble(repo.get_run(run_id), blobs, INST, "Map the system.")
    assert [s.name for s in ctx.sections] == [
        "artifact:dsl",
        "user_intent",
        "digest:dsl",
        "decisions",
        "open_questions",
        "glossary",
        "task",
    ]
    decisions = ctx.section("decisions").content.splitlines()  # type: ignore[union-attr]
    assert decisions[0].startswith("D-003")  # key decision of the digest first
    assert "{elements: assoc:NetworkAccess}" in decisions[2]
    assert ctx.section("open_questions").content == "Q-001 Which hosts?"  # type: ignore[union-attr]
    assert ctx.total_est_tokens() > 0


def test_answered_questions_reach_the_target_stage(repo, blobs, run_id, approved_dsl) -> None:
    question = repo.resolve_open_question(run_id, "Q-001", "  web01 and db01  ", "ann")
    assert question.status == "resolved" and question.resolved_by == "ann"
    assert question.resolution == "web01 and db01"
    ctx = assemble(repo.get_run(run_id), blobs, INST, "Map the system.")
    assert ctx.section("open_questions") is None
    answered = ctx.section("answered_questions")
    assert answered is not None and answered.tier == 1
    assert answered.content == "Q-001 Which hosts? — answer: web01 and db01"
    assert "Open: Which hosts?" not in ctx.section("digest:dsl").content  # type: ignore[union-attr]


def test_a_question_is_answered_once_and_within_the_cap(repo, run_id, approved_dsl) -> None:
    with pytest.raises(InvalidTransition, match="empty"):
        repo.resolve_open_question(run_id, "Q-001", "   ", "ann")
    with pytest.raises(CapExceeded):
        repo.resolve_open_question(run_id, "Q-001", "x" * (repo.caps.resolution + 1), "ann")
    with pytest.raises(InvalidTransition, match="unknown"):
        repo.resolve_open_question(run_id, "Q-404", "yes", "ann")
    repo.resolve_open_question(run_id, "Q-001", "yes", "ann")
    with pytest.raises(InvalidTransition, match="already"):
        repo.resolve_open_question(run_id, "Q-001", "no", "bob")


def test_output_is_deterministic_and_survives_export_import(repo, blobs, run_id, approved_dsl) -> None:
    first = assemble(repo.get_run(run_id), blobs, INST, "task").render()
    assert assemble(repo.get_run(run_id), blobs, INST, "task").render() == first
    other = LCORepository(MemoryDocumentStore())
    import_run(other, blobs, export_run(repo, blobs, run_id))
    assert assemble(other.get_run(run_id), blobs, INST, "task").render() == first


def test_invalidated_decisions_never_appear(repo, blobs, run_id, approved_dsl) -> None:
    _, d2, _ = approved_dsl
    protocol.override(repo, run_id, DSL, "u", [d2], "wrong")
    text = assemble(repo.get_run(run_id), blobs, DSL, "task").render()
    assert d2 not in text and "D-001" in text


def test_focus_filter_uses_prefix_rule(repo, blobs, run_id, approved_dsl) -> None:
    ctx = assemble(repo.get_run(run_id), blobs, INST, "task", focus_elements={"Host.access"})
    assert ctx.section("decisions").content.startswith("D-001")  # type: ignore[union-attr]
    assert "D-002" not in ctx.render() and "assoc:NetworkAccess (association)" not in ctx.render()
    assert "Host (asset_type)" in ctx.section("glossary").content  # type: ignore[union-attr]


def test_current_stage_decisions_toggle(repo, blobs, run_id, approved_dsl) -> None:
    add_decision(repo, run_id, INST, ["inst:web01"], "web01 is a Host")
    lco = repo.get_run(run_id)
    assert "D-004" in assemble(lco, blobs, INST, "t").render()
    assert "D-004" not in assemble(lco, blobs, INST, "t", include_current_stage_decisions=False).render()


def test_tier0_sha_mismatch_raises(repo, blobs, run_id, approved_dsl) -> None:
    lco = repo.get_run(run_id)
    artifact = lco.artifacts[0]
    from pathlib import Path

    Path(artifact.blob_uri.removeprefix("file://")).write_bytes(b'["tampered"]')
    with pytest.raises(BlobIntegrityError):
        assemble(lco, blobs, INST, "task")


def test_digest_rejects_bad_references_then_retries(repo, blobs, settings, run_id) -> None:
    make_ready(repo, blobs, run_id, DSL, ["Host"])
    own = add_decision(repo, run_id, DSL, ["Host"])
    other = add_decision(repo, run_id, INST, ["inst:a"])
    bad = {
        "intent_summary": "x" * 900,
        "key_decision_ids": ["D-404", other],
        "open_question_ids": ["Q-009"],
        "glossary_elements": ["Nope"],
    }
    good = {
        "intent_summary": "ok",
        "key_decision_ids": [own],
        "open_question_ids": [],
        "glossary_elements": [],
    }
    fake = FakeLLMClient(script=[bad, good])
    writer = DigestWriter(fake, settings)
    repo.set_stage_status(run_id, DSL, StageStatus.APPROVED)
    draft = writer.write(repo.get_run(run_id), blobs, DSL)
    assert draft.key_decision_ids == [own]
    retry_prompt = fake.calls[1].prompt
    for code in (
        "CAP_EXCEEDED",
        "DIGEST_UNKNOWN_DECISION",
        "DIGEST_DECISION_OTHER_STAGE",
        "DIGEST_UNKNOWN_QUESTION",
        "DIGEST_UNKNOWN_ELEMENT",
    ):
        assert code in retry_prompt
    with pytest.raises(LLMOutputError):
        DigestWriter(FakeLLMClient(script=[bad, bad]), settings).write(repo.get_run(run_id), blobs, DSL)


def test_digest_rejects_invalidated_decision(repo, blobs, settings, run_id) -> None:
    make_ready(repo, blobs, run_id, DSL, ["Host"])
    own = add_decision(repo, run_id, DSL, ["Host"])
    repo.invalidate_decisions(run_id, [own], "G-001", "r")
    answer = {
        "intent_summary": "ok",
        "key_decision_ids": [own],
        "open_question_ids": [],
        "glossary_elements": [],
    }
    with pytest.raises(LLMOutputError) as e:
        DigestWriter(FakeLLMClient(script=[answer, answer]), settings).write(repo.get_run(run_id), blobs, DSL)
    assert "DIGEST_DECISION_INVALIDATED" in str(e.value)


def test_digest_hands_on_answered_questions(repo, blobs, settings, run_id) -> None:
    make_ready(repo, blobs, run_id, DSL, ["Host"])
    repo.add_open_question(run_id, QuestionDraft(raised_in_stage=DSL, target_stage=INST, text="Which hosts?"))
    repo.resolve_open_question(run_id, "Q-001", "web01", "ann")
    answer = {
        "intent_summary": "ok",
        "key_decision_ids": [],
        "open_question_ids": ["Q-001"],
        "glossary_elements": [],
    }
    fake = FakeLLMClient(script=[answer])
    repo.set_stage_status(run_id, DSL, StageStatus.APPROVED)
    draft = DigestWriter(fake, settings).write(repo.get_run(run_id), blobs, DSL)
    assert draft.open_question_ids == ["Q-001"]
    assert "Q-001: Which hosts? (answered: web01)" in fake.calls[0].prompt
