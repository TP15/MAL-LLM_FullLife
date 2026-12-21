"""Open the reference model of a lifecycle case as an ordinary run (D-050).

The reviewed reference artefacts (language, instance model, simulation config) are submitted as human
edits of the supervisor who opens them, each with a rationale that names the reference file. Every
artefact is checked by the same deterministic validator that guards its gate; a gate is approved (by that
supervisor, with a comment that says so) only after the validator passed, so the run satisfies the
Validated Handoff Protocol like any other. Afterwards the simulation runs (deterministic code). Model calls
are the ones every approval makes (StageDigest, glossary of undescribed elements); with the offline fake
provider ``eval/fixtures/reference_run`` answers them. The report is left to the supervisor ("Write report").
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from mal_copilot.errors import MalCopilotError
from mal_copilot.evaluation.cases import Case
from mal_copilot.evaluation.documentation import strip_documentation as stripped
from mal_copilot.evaluation.language import compiled_spec, langspec_to_model
from mal_copilot.lco.models import DecisionDraft, StageId
from mal_copilot.pipeline import Copilots, with_settings
from mal_copilot.stages.common.language import LanguageView
from mal_copilot.stages.stage2_instance.convert import from_toolbox_dict

REFERENCE_PROJECT = "reference-models"


class ReferenceRunError(MalCopilotError):
    code = "REFERENCE_RUN_FAILED"


@dataclass
class ReferenceRun:
    run_id: str
    project_id: str | None
    metrics: dict[str, object] | None


def _rationale(case: Case, name: str, cap: int) -> str:
    rel = case.spec.references.get(name, "")
    text = (
        f"Reference model of evaluation case {case.id} ({case.spec.title}), taken unchanged from "
        f"eval/cases/{case.id}/{rel} (reviewed reference, see the case description)."
    )
    return text if len(text) <= cap else text[: cap - 1] + "…"


def _clip(text: str, cap: int) -> str:
    return text if len(text) <= cap else text[: cap - 1] + "…"


def _check(stage: StageId, result: object) -> None:
    passed = getattr(result, "passed", False)
    if not passed:
        diagnostics = getattr(result, "diagnostics", [])
        detail = "; ".join(f"{d.code}: {d.message}" for d in diagnostics[:5])
        raise ReferenceRunError(f"the reference of stage {stage.value} failed validation: {detail}")


def reference_copilots(copilots: Copilots, undocumented_case: str | None = None) -> Copilots:
    """Offline (fake provider): the recorded digest answers of ``eval/fixtures/reference_run``.

    ``undocumented_case``: the reference language of this case is opened without its documentation (B-DOC,
    D-085); its approval then also asks for a glossary, answered offline by
    ``eval/fixtures/reference_run_undocumented/<case>``.
    """
    if copilots.settings.llm_provider != "fake":
        return copilots
    fixtures = copilots.settings.evaluation_dir() / "fixtures" / "reference_run"
    if undocumented_case is not None:
        fixtures = fixtures.with_name("reference_run_undocumented") / undocumented_case
    return with_settings(copilots, copilots.settings.model_copy(update={"fake_fixtures_dir": str(fixtures)}))


def open_reference_stage1(
    copilots: Copilots,
    case: Case,
    actor: str,
    comment: str,
    project_id: str | None = None,
    name: str | None = None,
    decisions: list[DecisionDraft] | None = None,
    strip_documentation: bool = False,
) -> str:
    """A run whose stage 1 is the case's reference language, approved after the stage-1 validator passed.

    ``decisions``: further stage-1 design decisions recorded before the gate (the case's reference
    decisions, D-079), so they are part of the stage-1 digest like any decision of a normal run.
    ``strip_documentation``: every description of the language is emptied before it is submitted (B-DOC,
    D-085); element names, steps, distributions and associations are unchanged.
    """
    cap = copilots.settings.caps.rationale
    run_id = copilots.dsl.create_run(
        case.input_text("cti"),
        name=(name or f"Reference {case.id}: {case.spec.title}")[:120],
        project_id=project_id,
    )
    source = case.reference_text("reference_language")
    spec = compiled_spec(source)
    if spec is None:
        raise ReferenceRunError(f"the reference language of {case.id} does not compile")
    model = langspec_to_model(spec)
    rationale = _rationale(case, "reference_language", cap)
    if strip_documentation:
        model = stripped(model)
        rationale = _clip(rationale.rstrip(".…") + ", with every user info removed (B-DOC).", cap)
    result = copilots.dsl.submit_human_edit(run_id, model.model_dump(mode="json"), rationale, actor)
    _check(StageId.DSL, result)
    if decisions:
        copilots.dsl.persist_rationale(run_id, decisions, [])
    copilots.dsl.approve(run_id, actor, comment)
    return run_id


def open_reference_run(
    copilots: Copilots, case: Case, actor: str, project_id: str | None = None
) -> ReferenceRun:
    if case.spec.kind != "lifecycle":
        raise ReferenceRunError(
            f"case {case.id} has no complete reference model (only lifecycle cases L1-L3 have one)",
            "NO_REFERENCE_MODEL",
        )
    if not actor.strip():
        raise ReferenceRunError("a supervisor name is required", "ACTOR_REQUIRED")
    copilots = reference_copilots(copilots)
    cap = copilots.settings.caps.rationale
    comment = f"Reference model of case {case.id} opened by {actor}; the gate validator passed."
    run_id = open_reference_stage1(copilots, case, actor, comment, project_id)
    source = case.reference_text("reference_language")

    view = LanguageView.from_source(copilots.dsl.current_source(run_id) or source)
    if case.has_reference("instance_spec"):
        instance = json.loads(case.reference_text("instance_spec"))
        note = "instance_spec"
    else:
        toolbox = json.loads(case.reference_text("reference_instance_model"))
        instance = from_toolbox_dict(toolbox, view).model_dump(mode="json")
        note = "reference_instance_model"
    result = copilots.instance.submit_human_edit(run_id, instance, _rationale(case, note, cap), actor)
    _check(StageId.INSTANCE, result)
    copilots.instance.approve(run_id, actor, comment)

    config = json.loads(case.reference_text("reference_sim_config"))
    result = copilots.simulation.submit_human_edit(
        run_id, config, _rationale(case, "reference_sim_config", cap), actor
    )
    _check(StageId.SIMULATION, result)
    copilots.simulation.approve(run_id, actor, comment)
    metrics = copilots.simulation.run_simulation(run_id)
    return ReferenceRun(run_id, project_id, metrics)
