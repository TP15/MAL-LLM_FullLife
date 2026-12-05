"""Q10 a: offline replay of a recorded unit (NFR-5).

The recorded model answers of the unit are written back into the fixture layout and the unit is run again
with the ``fake`` provider under the same condition. The replay is byte-identical when the final artefact
of every stage has the same sha256 as in the recorded run.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from mal_copilot.evaluation.cases import Case
from mal_copilot.evaluation.clients import restore_fixtures
from mal_copilot.evaluation.conditions import settings_for_condition
from mal_copilot.evaluation.metrics import median_range
from mal_copilot.evaluation.models import Condition, Unit
from mal_copilot.lco.models import ArtifactKind, EvalTag, LifecycleContext
from mal_copilot.stages.stage3_sim.job import execute

if TYPE_CHECKING:
    from mal_copilot.evaluation.experiments import ExperimentEngine

COMPARED = (
    ArtifactKind.MAL_SOURCE,
    ArtifactKind.INSTANCE_MODEL,
    ArtifactKind.GAP_REPORT,
    ArtifactKind.SIM_CONFIG,
    ArtifactKind.METRICS,
    ArtifactKind.ANALYST_REPORT,
)


def final_hashes(lco: LifecycleContext) -> dict[str, str]:
    out = {}
    for kind in COMPARED:
        found = [a for a in lco.artifacts if a.kind == kind]
        if found:
            out[kind.value] = max(found, key=lambda a: a.version).sha256
    return out


def seed_spread(case: Case, seeds: int) -> dict[str, float | int | None]:
    """Baseline P(success) of the reference model of a lifecycle case over ``seeds`` seeds (Q10 b)."""
    language = case.reference_text("reference_language")
    instance = case.reference_text("reference_instance_model")
    config = json.loads(case.reference_text("reference_sim_config"))
    values: list[float] = []
    for seed in range(1, seeds + 1):
        config["monte_carlo"]["seed"] = seed
        _, metrics = execute(language, instance, json.dumps(config))
        flat = metrics.get("flat", {})
        keys = sorted(k for k in flat if k.startswith("baseline.") and k.endswith(".p_success"))
        if keys:
            values.append(float(flat[keys[0]]))
    median, low, high = median_range(values)
    return {
        "seeds": seeds,
        "p_success_median": median,
        "p_success_min": low,
        "p_success_max": high,
        "p_success_spread": None if low is None or high is None else round(high - low, 6),
    }


def has_reference_model(case: Case) -> bool:
    names = ("reference_language", "reference_instance_model", "reference_sim_config")
    return case.spec.kind == "lifecycle" and all(case.has_reference(n) for n in names)


def replay_unit(engine: ExperimentEngine, experiment_id: str, unit: Unit) -> dict[str, Any]:
    """Replay the source unit of ``unit``; returns the fields of the replay unit."""
    if unit.unit_id.startswith("seeds|"):  # seed spread of a reference model: computed by the scorer
        return {"status": "done", "outcome": "scored only"}
    source_exp, source_unit_id = unit.unit_id.split("|", 1)
    source_doc = engine.get(source_exp)
    source = source_doc.unit(source_unit_id)
    if not source.recording_uri or not source.recording_sha256 or not source.run_id:
        return {"status": "error", "outcome": "no recording"}
    original = engine.repo.get_run(source.run_id)
    spec = source_doc.manifest.spec
    cond = next(c for c in source_doc.manifest.conditions if c.id == source.condition_id)
    case = engine.cases.get(source.case_id)
    recording = engine.blobs.get(source.recording_uri, source.recording_sha256)
    with tempfile.TemporaryDirectory(prefix="mal-replay-") as tmp:
        fixtures = restore_fixtures(recording, Path(tmp))
        replay_cond = Condition.model_validate(
            cond.model_dump() | {"provider": "fake", "model": "fake-model"}
        )
        settings = settings_for_condition(engine.settings, replay_cond, None, str(fixtures))
        copilots, _ = engine.copilots(settings)
        tag = EvalTag(
            experiment_id=experiment_id,
            case_id=case.id,
            condition_id=unit.condition_id,
            repetition=unit.repetition,
            unit_id=unit.unit_id,
        )
        if spec.generation == "stage1":
            run_id, outcome = engine._stage1(copilots, case, replay_cond, tag)
        else:
            run_id, outcome = engine._lifecycle(source_exp, copilots, case, replay_cond, tag, None)
    replayed = engine.repo.get_run(run_id)
    before, after = final_hashes(original), final_hashes(replayed)
    identical = before == after
    return {
        "status": "done",
        "run_id": run_id,
        "outcome": f"{outcome}; replay {'identical' if identical else 'differs'}",
    }
