"""Going back to an earlier gate: retiring later work (D-039), send back (D-040), branch runs (D-041)."""

from __future__ import annotations

import json

import pytest

from mal_copilot.errors import InvalidTransition
from mal_copilot.lco import protocol
from mal_copilot.lco.assembler import assemble
from mal_copilot.lco.branch import branch_run
from mal_copilot.lco.models import ArtifactKind, GateAction, QuestionDraft, StageId, StageStatus
from mal_copilot.pipeline import Copilots, reopen, send_back_gaps
from mal_copilot.stages.common.change_request import ChangeRequest
from mal_copilot.stages.stage1_dsl.service import Stage1Service
from mal_copilot.stages.stage2_instance.models import GapReport, InstanceSpec
from mal_copilot.stages.stage2_instance.service import Stage2Service
from tests.conftest import DEMO
from tests.unit.helpers import add_decision, digest_writer, make_ready

FIX = DEMO / "fixtures"
PAYMENT = "c-payment-provider"


# ---- D-039: what going back retires (protocol level, dummy adapters) ---------------------------


@pytest.fixture
def two_stage_run(repo, blobs, settings, run_id, dummy_adapters):
    """Stage 1 approved; stage 2 ready with a decision, an open and an answered question."""
    make_ready(repo, blobs, run_id, StageId.DSL, ["Host"])
    d1 = add_decision(repo, run_id, StageId.DSL, ["Host"])
    q1 = repo.add_open_question(
        run_id, QuestionDraft(raised_in_stage=StageId.DSL, target_stage=StageId.INSTANCE, text="Which hosts?")
    )
    protocol.approve(repo, blobs, run_id, StageId.DSL, "a", None, digest_writer(settings))
    make_ready(repo, blobs, run_id, StageId.INSTANCE, ["inst:h1"])
    d2 = add_decision(repo, run_id, StageId.INSTANCE, ["inst:h1"])
    q2 = repo.add_open_question(
        run_id, QuestionDraft(raised_in_stage=StageId.INSTANCE, target_stage=StageId.SIMULATION, text="gap?")
    )
    q3 = repo.add_open_question(
        run_id, QuestionDraft(raised_in_stage=StageId.INSTANCE, target_stage=StageId.SIMULATION, text="ok?")
    )
    repo.resolve_open_question(run_id, q3.question_id, "accepted", "a")
    return {"d1": d1, "q1": q1.question_id, "d2": d2, "q2": q2.question_id, "q3": q3.question_id}


@pytest.mark.parametrize("how", ["reopen", "override"])
def test_going_back_retires_the_work_of_later_stages(repo, blobs, run_id, two_stage_run, how) -> None:
    ids = two_stage_run
    if how == "reopen":
        event = protocol.reopen(repo, run_id, StageId.DSL, "a", "extend")
    else:
        event = protocol.override(repo, run_id, StageId.DSL, "a", [ids["d1"]], "wrong")
    lco = repo.get_run(run_id)
    assert lco.status(StageId.DSL) == StageStatus.IN_PROGRESS
    assert lco.status(StageId.INSTANCE) == StageStatus.STALE
    assert event.stale_stages == [StageId.INSTANCE]
    assert event.superseded_decision_ids == [ids["d2"]] and event.superseded_question_ids == [ids["q2"]]
    assert lco.decision(ids["d2"]).status == "superseded"
    assert lco.decision(ids["d2"]).superseded_by == event.event_id
    assert lco.question(ids["q2"]).status == "superseded"
    # untouched: the reopened stage's own work and the supervisor's answers
    assert lco.question(ids["q1"]).status == "open"
    assert lco.question(ids["q3"]).status == "resolved"
    assert lco.decision(ids["d1"]).status == ("active" if how == "reopen" else "invalidated")
    assert lco.glossary_for(StageId.INSTANCE) == []
    # superseded work never reaches a copilot
    text = assemble(lco, blobs, StageId.INSTANCE, "task").render()
    assert ids["d2"] not in text and "gap?" not in text
    with pytest.raises(InvalidTransition) as exc:
        repo.resolve_open_question(run_id, ids["q2"], "late answer", "a")
    assert exc.value.code == "QUESTION_SUPERSEDED"


def test_gate_status_lists_what_going_back_retires(repo, run_id, two_stage_run) -> None:
    gate = protocol.gate_conditions(repo.get_run(run_id), StageId.DSL)
    assert gate["stale_on_override_or_reopen"] == ["instance"]
    assert gate["superseded_on_override_or_reopen"] == {
        "decision_ids": [two_stage_run["d2"]],
        "question_ids": [two_stage_run["q2"]],
    }


# ---- D-041: branch runs ------------------------------------------------------------------------


def test_branch_copies_the_kept_stages_and_leaves_the_parent_unchanged(
    repo, blobs, run_id, two_stage_run
) -> None:
    before = repo.documents.read(run_id)[0]
    new_id = branch_run(repo, blobs, run_id, StageId.DSL, "a", "try another language", name="variant")
    assert repo.documents.read(run_id)[0] == before  # the parent is only read

    parent, branch = repo.get_run(run_id), repo.get_run(new_id)
    assert branch.forked_from.run_id == run_id and branch.forked_from.stage == StageId.DSL
    assert branch.name == "variant" and branch.token_ledger == []
    assert branch.status(StageId.DSL) == StageStatus.APPROVED
    assert branch.status(StageId.INSTANCE) == StageStatus.NOT_STARTED
    assert {a.stage for a in branch.artifacts} == {StageId.DSL}
    assert [d.decision_id for d in branch.decisions] == [two_stage_run["d1"]]
    assert [q.question_id for q in branch.open_questions] == [two_stage_run["q1"]]
    assert branch.digests == [d for d in parent.digests if d.stage == StageId.DSL]
    for artifact in branch.artifacts:  # same ids and content, blobs of the branch
        original = parent.artifact(artifact.artifact_id)
        assert artifact.sha256 == original.sha256 and artifact.run_id == new_id
        assert f"/{new_id}/" in artifact.blob_uri
        assert blobs.get(artifact.blob_uri, artifact.sha256) == blobs.get(original.blob_uri, original.sha256)
    # the branch is a normal run: stage 1 can be reopened there, the parent keeps going
    protocol.reopen(repo, new_id, StageId.DSL, "a", "rework")
    assert repo.get_run(run_id).status(StageId.INSTANCE) == StageStatus.READY_FOR_GATE
    assert [s.run_id for s in repo.list_runs() if s.forked_from] == [new_id]


# ---- D-040: send the gaps of stage 2 back to gate 1 (demo case, fake LLM) ----------------------


@pytest.fixture
def copilots(repo, blobs, fake, settings) -> Copilots:
    fake.fixtures_dir = FIX
    args = (repo, blobs, fake, settings)
    from mal_copilot.stages.stage3_sim.service import Stage3Service

    return Copilots(
        settings, repo, blobs, fake, Stage1Service(*args), Stage2Service(*args), Stage3Service(*args)
    )


@pytest.fixture
def gap_run(copilots: Copilots) -> str:
    """The demo case after stage 2: the payment provider is a gap."""
    run_id = copilots.dsl.generate("CTI").run_id
    copilots.dsl.approve(run_id, "analyst")
    assert copilots.instance.generate(run_id, (DEMO / "system.md").read_text()).passed
    return run_id


def _gap_questions(lco) -> list:
    return [q for q in lco.open_questions if q.about == f"gap:{PAYMENT}"]


def test_change_request_is_built_from_the_stored_gap_report(copilots, gap_run) -> None:
    request = copilots.instance.change_request(gap_run, "analyst", note="also model the CDN")
    [gap] = request.gaps
    assert gap.component_id == PAYMENT and gap.closest_type == "Server"
    assert gap.source_quote and gap.source_quote in (DEMO / "system.md").read_text()  # verbatim (D-035)
    text = request.instruction()
    assert gap.name in text and gap.source_quote in text and "also model the CDN" in text
    assert request.diagnostics == []  # the instance model passed
    with pytest.raises(InvalidTransition) as exc:
        copilots.instance.change_request(gap_run, "analyst", components=["c-unknown"])
    assert exc.value.code == "SEND_BACK_EMPTY"


def test_send_back_in_place_reopens_gate_1_and_retires_stage_2(copilots, gap_run) -> None:
    [question] = _gap_questions(copilots.repo.get_run(gap_run))
    result = send_back_gaps(copilots, gap_run, "analyst")
    lco = copilots.repo.get_run(gap_run)
    assert result.run_id == gap_run and not result.branched
    assert result.event.action == GateAction.SEND_BACK and result.event.source_stage == StageId.INSTANCE
    assert lco.status(StageId.DSL) == StageStatus.IN_PROGRESS
    assert lco.status(StageId.INSTANCE) == StageStatus.STALE
    assert lco.question(question.question_id).status == "superseded"
    assert all(d.status == "superseded" for d in lco.decisions if d.stage == StageId.INSTANCE)
    artifact = lco.artifact(result.change_request_artifact_id)
    assert artifact.kind == ArtifactKind.CHANGE_REQUEST and artifact.stage == StageId.DSL
    stored = ChangeRequest.model_validate_json(copilots.blobs.get(artifact.blob_uri, artifact.sha256))
    assert [g.component_id for g in stored.gaps] == [PAYMENT] and stored.source_run_id == gap_run


def test_send_back_as_branch_keeps_the_run(copilots, fake, gap_run) -> None:
    before = copilots.repo.documents.read(gap_run)[0]
    result = send_back_gaps(copilots, gap_run, "analyst", branch=True, name="with payment provider")
    assert copilots.repo.documents.read(gap_run)[0] == before
    branch = copilots.repo.get_run(result.run_id)
    assert result.branched and branch.forked_from.run_id == gap_run
    assert branch.status(StageId.DSL) == StageStatus.IN_PROGRESS
    assert branch.status(StageId.INSTANCE) == StageStatus.NOT_STARTED
    assert branch.latest_artifact(StageId.DSL, ArtifactKind.CHANGE_REQUEST) is not None
    dsl_question = next(q for q in branch.open_questions if q.raised_in_stage == StageId.DSL)

    # the stage-1 copilot extends the language; proposed answers only for offered questions
    asset = {
        "name": "ExternalService",
        "description": "A service hosted by a third party, e.g. the payment provider.",
        "is_abstract": False,
        "extends": "Machine",
        "attack_steps": [],
    }
    fake.fixtures_dir = None
    fake.script = [
        {
            "operations": [{"op": "add", "path": "/categories/0/assets/-", "value_json": json.dumps(asset)}],
            "decisions": [
                {"summary": "Add ExternalService", "rationale": "Gap of stage 2.", "assumptions": []}
            ],
            "answered_questions": [
                {"question_id": dsl_question.question_id, "answer": "Covered by ExternalService."},
                {"question_id": "Q-999", "answer": "invented"},
            ],
        }
    ]
    outcome = copilots.dsl.apply_change_request(result.run_id, "analyst")
    assert outcome.passed and "payment provider" in outcome.message.lower()
    assert "COMPONENTS WITHOUT A FITTING ASSET TYPE" in fake.calls[-1].prompt
    branch = copilots.repo.get_run(result.run_id)
    assert branch.status(StageId.DSL) == StageStatus.READY_FOR_GATE  # the gate stays with the human
    assert "ExternalService" in copilots.dsl.current_source(result.run_id)
    proposed = branch.question(dsl_question.question_id)
    assert proposed.status == "open" and proposed.proposed_resolution == "Covered by ExternalService."
    assert branch.question("Q-999") is None


def test_send_back_needs_findings_and_an_earlier_stage(copilots, repo, blobs, gap_run) -> None:
    with pytest.raises(InvalidTransition) as exc:
        protocol.send_back(repo, blobs, gap_run, StageId.DSL, StageId.INSTANCE, "a", "r", b"{}")
    assert exc.value.code == "SEND_BACK_DIRECTION"


def test_reopen_in_branch(copilots, gap_run) -> None:
    copilots.instance.approve(gap_run, "analyst")
    result = reopen(copilots, gap_run, StageId.INSTANCE, "analyst", "map differently", branch=True)
    assert copilots.repo.get_run(gap_run).status(StageId.INSTANCE) == StageStatus.APPROVED
    branch = copilots.repo.get_run(result.run_id)
    assert branch.status(StageId.DSL) == StageStatus.APPROVED
    assert branch.status(StageId.INSTANCE) == StageStatus.IN_PROGRESS
    with pytest.raises(InvalidTransition):  # nothing to reopen -> no orphan branch
        reopen(copilots, result.run_id, StageId.SIMULATION, "analyst", "x", branch=True)
    assert len(copilots.repo.list_runs()) == 2


# ---- D-039: gap questions follow the current instance model -------------------------------------


def test_gap_questions_are_synchronised_with_each_version(copilots, gap_run) -> None:
    service: Stage2Service = copilots.instance
    spec, report = service.current(gap_run)
    assert len(_gap_questions(copilots.repo.get_run(gap_run))) == 1
    # a second version with the same gap raises no duplicate
    assert service.sync_gap_questions(gap_run, spec, report) == []
    # the gap is closed (component mapped onto an asset): its question is superseded
    server = spec.assets[0]
    mapped = InstanceSpec(
        assets=[*spec.assets, server.model_copy(update={"id": "payment", "source_component": PAYMENT})],
        links=spec.links,
    )
    service.sync_gap_questions(gap_run, mapped, report)
    assert [q.status for q in _gap_questions(copilots.repo.get_run(gap_run))] == ["superseded"]
    # the gap reappears: a fresh question
    service.sync_gap_questions(gap_run, spec, GapReport.model_validate(report.model_dump()))
    assert [q.status for q in _gap_questions(copilots.repo.get_run(gap_run))] == ["superseded", "open"]


# ---- API ---------------------------------------------------------------------------------------


def test_send_back_api(copilots, gap_run) -> None:
    from fastapi.testclient import TestClient

    from mal_copilot.api.app import create_app

    client = TestClient(create_app(lambda: copilots))
    preview = client.get(f"/v1/runs/{gap_run}/instance/send-back").json()
    assert [i["component_id"] for i in preview["items"]] == [PAYMENT]
    assert preview["stale_stages"] == ["instance"] and preview["superseded_question_ids"]
    assert client.post(f"/v1/runs/{gap_run}/instance/send-back", json={"actor": " "}).status_code == 409
    body = client.post(f"/v1/runs/{gap_run}/instance/send-back", json={"actor": "a", "branch": True}).json()
    assert body["branched"] and body["run_id"] != gap_run and body["event"]["action"] == "send_back"
    branch = client.post(
        f"/v1/runs/{gap_run}/branches", json={"stage": "dsl", "actor": "a", "reason": "variant"}
    ).json()
    assert client.get(f"/v1/runs/{branch['run_id']}").json()["forked_from"]["run_id"] == gap_run
