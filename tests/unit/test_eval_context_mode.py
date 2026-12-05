"""WP7 M2: context mode (D-045) of the assembler and its storage in the LCO."""

from __future__ import annotations

import pytest

from mal_copilot.lco import protocol
from mal_copilot.lco.assembler import assemble
from mal_copilot.lco.branch import branch_run
from mal_copilot.lco.models import EvalTag, GlossaryEntry, QuestionDraft, StageId
from mal_copilot.pipeline import ledger_csv
from tests.unit.helpers import add_decision, approve, make_ready

pytestmark = pytest.mark.usefixtures("dummy_adapters")
DSL, INST = StageId.DSL, StageId.INSTANCE


@pytest.fixture
def approved(repo, blobs, settings, run_id):
    make_ready(repo, blobs, run_id, DSL, ["Host", "Host.access"])
    add_decision(repo, run_id, DSL, ["Host"], "Host is abstract")
    repo.add_open_question(run_id, QuestionDraft(raised_in_stage=DSL, target_stage=INST, text="Which hosts?"))
    repo.replace_glossary(
        run_id,
        DSL,
        [
            GlossaryEntry(
                stage=DSL, element="Host", kind="asset_type", definition="A computer", source_artifact_id="x"
            )
        ],
    )
    approve(repo, blobs, settings, run_id, DSL)
    protocol.start_stage(repo, run_id, INST, "u")
    return run_id


FULL = ["artifact:dsl", "user_intent", "digest:dsl", "decisions", "open_questions", "glossary", "task"]


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("full", FULL),
        ("artifact_only", ["artifact:dsl", "task"]),
        ("no_decisions", [s for s in FULL if s != "decisions"]),
    ],
)
def test_sections_per_mode(repo, blobs, approved, mode, expected) -> None:
    ctx = assemble(repo.get_run(approved), blobs, INST, "Map the system.", context_mode=mode)
    assert [s.name for s in ctx.sections] == expected


def test_mode_of_the_run_is_used_and_default_is_full(repo, blobs, approved) -> None:
    lco = repo.get_run(approved)
    assert lco.context_mode == "full" and lco.eval_tag is None
    assert [s.name for s in assemble(lco, blobs, INST, "t").sections] == FULL
    tag = EvalTag(experiment_id="Q6", case_id="L1", condition_id="artifact_only", repetition=1, unit_id="u")
    repo.set_eval_settings(approved, "artifact_only", tag)
    lco = repo.get_run(approved)
    assert lco.context_mode == "artifact_only" and lco.eval_tag == tag
    assert [s.name for s in assemble(lco, blobs, INST, "t").sections] == ["artifact:dsl", "task"]
    assert ledger_csv(repo, approved).splitlines()[0].endswith(",context_mode")
    assert repo.list_runs()[0].eval_tag == tag


def test_branch_keeps_the_mode(repo, blobs, approved) -> None:
    tag = EvalTag(experiment_id="Q6", case_id="L1", condition_id="c", repetition=1, unit_id="u")
    repo.set_eval_settings(approved, "no_decisions", tag)
    branch = repo.get_run(branch_run(repo, blobs, approved, DSL, "eval", "fixed stage 1"))
    assert branch.context_mode == "no_decisions" and branch.eval_tag is None
