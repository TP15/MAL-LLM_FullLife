"""Q7 perturbation: override one probe decision at its gate and regenerate the later stages.

After a passing lifecycle run, the first probe of the case whose upstream decision belongs to stage 2
(instance) is taken; its decision is rejected with a gate override (D-002: the decision becomes
``invalidated``, stage 2 reopens, stage 3 becomes stale). Stages 2 and 3 are then generated again under the
same automatic-approval rule. The scorers check that the invalidated decision never reaches a context or the
report (``context_membership``, ``report_citations``) and how the probes behave afterwards.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mal_copilot.evaluation.cases import Case
from mal_copilot.evaluation.probes import load_probes
from mal_copilot.lco.models import StageId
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
