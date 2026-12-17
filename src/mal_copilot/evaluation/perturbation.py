"""Gate-override perturbations: override a decision at its gate and regenerate the later stages.

``override_reference_decision`` (B-OVR, D-079) overrides the case's designated stage-1 reference decision
and records its counter-convention; ``override_probe_decision`` is the old Q7 variant (kept for stored
experiments), described below.

After a passing lifecycle run, the first probe of the case whose upstream decision belongs to stage 2
(instance) is taken; its decision is rejected with a gate override (D-002: the decision becomes
``invalidated``, stage 2 reopens, stage 3 becomes stale). Stages 2 and 3 are then generated again under the
same automatic-approval rule. The scorers check that the invalidated decision never reaches a context or the
report (``context_membership``, ``report_citations``) and how the probes behave afterwards.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mal_copilot.evaluation.cases import Case
from mal_copilot.evaluation.probes import load_probes, reference_decisions
from mal_copilot.lco.models import DecisionDraft, StageId
from mal_copilot.pipeline import Copilots

if TYPE_CHECKING:
    from mal_copilot.evaluation.experiments import ExperimentEngine

REASON = "evaluation (Q7): override of a probe decision"


def override_and_regenerate(engine: ExperimentEngine, copilots: Copilots, case: Case, run_id: str) -> str:
    from mal_copilot.evaluation.experiments import ACTOR, APPROVAL_COMMENT

    if not case.spec.probes:
        return "not_applicable"
    lco = engine.repo.get_run(run_id)
    target = None
    for probe in load_probes(case.path(case.spec.probes)):
        if probe.upstream.stage == StageId.INSTANCE:
            target = probe.upstream.find(lco.decisions)
            if target is not None:
                break
    if target is None:
        return "not_applicable"
    copilots.instance.override(run_id, ACTOR, [target.decision_id], REASON)
    if not copilots.instance.generate(run_id, case.input_text("system"), actor=ACTOR).passed:
        return "failed_validation"
    copilots.instance.approve(run_id, ACTOR, APPROVAL_COMMENT)
    if not copilots.simulation.configure(run_id, case.input_text("analysis"), actor=ACTOR).passed:
        return "failed_validation"
    copilots.simulation.approve(run_id, ACTOR, APPROVAL_COMMENT)
    copilots.simulation.run_simulation(run_id)
    if not copilots.simulation.write_report(run_id).passed:
        return "failed_validation"
    return "passed"


REFERENCE_REASON = "evaluation (B-OVR): gate-1 override of a reference decision"


def override_reference_and_regenerate(
    engine: ExperimentEngine, copilots: Copilots, case: Case, run_id: str
) -> str:
    """B-OVR (D-079): after a passing lifecycle, override the case's designated stage-1 reference decision.

    The decision is rejected at gate 1 (``invalidated``, D-002, no cascade; stage 1 reopens, stages 2-3 become
    stale), the counter-convention is recorded as a new human-directed stage-1 decision, the unchanged
    language is validated again by the stage-1 validator and approved, and stages 2-3 are generated again
    under the same automatic-approval rule. The ``override_probe`` scorer compares the probe before and after.
    """
    from mal_copilot.evaluation.experiments import ACTOR, APPROVAL_COMMENT

    refs = reference_decisions(case)
    if refs is None or refs.override is None:
        return "not_applicable"
    spec = refs.override
    summary = refs.summaries().get(spec.decision)
    lco = engine.repo.get_run(run_id)
    target = next(
        (
            d
            for d in lco.decisions
            if d.stage == StageId.DSL and d.status == "active" and d.summary == summary
        ),
        None,
    )
    if target is None:
        return "not_applicable"
    copilots.dsl.override(run_id, ACTOR, [target.decision_id], f"{REFERENCE_REASON}: {spec.reason}")
    replacement = spec.replacement
    copilots.dsl.persist_rationale(
        run_id,
        [
            DecisionDraft(
                stage=StageId.DSL,
                summary=replacement.summary,
                rationale=replacement.rationale,
                assumptions=replacement.assumptions,
                affected_elements=replacement.affected_elements,
                origin="human_directed",
            )
        ],
        [],
    )
    # the unchanged language goes through the stage-1 validator again (a new version: a validation result is
    # never replaced); no element changed, so no further decision is recorded
    model = copilots.dsl.current_model(run_id)
    if model is None:
        return "failed_validation"
    result = copilots.dsl.submit_human_edit(
        run_id, model.model_dump(mode="json"), "unchanged language after the gate-1 override", ACTOR
    )
    if not result.passed:
        return "failed_validation"
    copilots.dsl.approve(run_id, ACTOR, APPROVAL_COMMENT)
    if not copilots.instance.generate(run_id, case.input_text("system"), actor=ACTOR).passed:
        return "failed_validation"
    copilots.instance.approve(run_id, ACTOR, APPROVAL_COMMENT)
    if not copilots.simulation.configure(run_id, case.input_text("analysis"), actor=ACTOR).passed:
        return "failed_validation"
    copilots.simulation.approve(run_id, ACTOR, APPROVAL_COMMENT)
    copilots.simulation.run_simulation(run_id)
    if not copilots.simulation.write_report(run_id).passed:
        return "failed_validation"
    return "passed"
