"""Scoring of an experiment (FR-19 - FR-24, FR-27).

For every finished unit the scorers of the experiment are applied to its artefact; judged scorers run once
per judge (judge matrix, FR-23) and get a cross-judge record (``judge="majority"``). Every record is
stored as one JSON document. A record is identified by (experiment, unit, artefact, run, scorer, judge,
judge model); an existing record without error is kept, so scoring is idempotent and an interrupted
scoring continues where it stopped. Raw judge answers are blobs, so ``offline=True`` recomputes all scores
from the stored answers without any call (NFR-2).
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

from pydantic import SecretStr

from mal_copilot.evaluation.judges import JudgeCaller, judge_family
from mal_copilot.evaluation.models import ExperimentDoc, ScoreRecord, Unit
from mal_copilot.evaluation.scorers import SCORERS, JudgeSession, ScoreOutput, Scorer, ScoringEnv, Target
from mal_copilot.lco.models import ArtifactKind, StageId
from mal_copilot.llm.providers import preload_sdks

if TYPE_CHECKING:
    from mal_copilot.evaluation.experiments import ExperimentEngine

log = logging.getLogger(__name__)
SCORED_STATUSES = ("done", "failed_validation")
NO_JUDGE = "-"


def record_id(
    experiment_id: str, unit: Unit, artefact: str, scorer: str, judge: str | None, model: str
) -> str:
    body = json.dumps([experiment_id, unit.unit_id, artefact, unit.run_id, scorer, judge or NO_JUDGE, model])
    return hashlib.sha256(body.encode()).hexdigest()[:32]


def scored_units(doc: ExperimentDoc, pilot: bool = False) -> list[Unit]:
    return [
        u
        for u in doc.units
        if u.pilot == pilot and not u.unit_id.startswith("fixed:") and u.status in SCORED_STATUSES
    ]


def target_for(engine: ExperimentEngine, doc: ExperimentDoc, unit: Unit) -> Target | None:
    case = engine.cases.get(unit.case_id)
    exp_id = doc.id
    if doc.manifest.spec.generation == "none":
        if not unit.artefact:
            return None
        return Target(exp_id, unit, case, unit.artefact, case.reference_text(unit.artefact))
    if unit.unit_id.startswith("seeds|"):  # Q10 b: reference model, no run
        return Target(exp_id, unit, case, "reference_model", None)
    if not unit.run_id:
        return None
    run = engine.repo.get_run(unit.run_id)
    art = run.latest_artifact(StageId.DSL, ArtifactKind.MAL_SOURCE)
    source = engine.blobs.get(art.blob_uri, art.sha256).decode("utf-8") if art else None
    cond = next((c for c in doc.manifest.conditions if c.id == unit.condition_id), None)
    if cond is None and run.eval_tag is not None:  # derived / replay: condition of the source experiment
        source_doc = engine.store.get(run.eval_tag.experiment_id)
        conds = source_doc.manifest.conditions if source_doc else []
        cond = next((c for c in conds if c.id == run.eval_tag.condition_id), None)
    family = judge_family(cond.provider) if cond else None
    return Target(exp_id, unit, case, "language", source, run, family)


def _record(
    target: Target, scorer: Scorer, rid: str, judge: str | None, out: ScoreOutput, error: str | None
) -> ScoreRecord:
    unit = target.unit
    return ScoreRecord(
        record_id=rid,
        experiment_id=target.experiment_id,
        unit_id=unit.unit_id,
        case_id=unit.case_id,
        condition_id=unit.condition_id,
        repetition=unit.repetition,
        artefact=target.artefact,
        run_id=unit.run_id,
        scorer=scorer.name,
        judge=judge,
        judge_family=judge_family(judge) if judge and judge != "majority" else None,
        generator_family=target.generator_family,
        values=out.values,
        decisions=out.decisions,
        raw_answers=out.raw_answers,
        usage=out.usage,
        error=error,
    )


def score_experiment(
    engine: ExperimentEngine,
    experiment_id: str,
    keys: dict[str, SecretStr] | None = None,
    pilot: bool = False,
    judges: list[str] | None = None,
    scorers: list[str] | None = None,
    force: bool = False,
    offline: bool = False,
) -> list[ScoreRecord]:
    """Apply the scorers to all finished units; returns the records of this call (stored or kept)."""
    preload_sdks()  # judges run in parallel threads: no concurrent first import of the SDKs (D-080)
    doc = engine.get(experiment_id)
    spec = doc.manifest.spec
    judge_ids = judges if judges is not None else spec.judges
    env = ScoringEnv(engine.settings, engine.blobs, engine.eval_dir)
    callers = {
        j: JudgeCaller(engine.settings, j, engine.store, engine.blobs, experiment_id, keys, offline=offline)
        for j in judge_ids
    }
    records: list[ScoreRecord] = []
    budget = spec.budget

    def over_budget() -> bool:
        return engine._over_budget(engine.get(experiment_id), budget)

    def one(target: Target, scorer: Scorer, judge: str | None) -> ScoreRecord:
        model = callers[judge].model if judge else ""
        rid = record_id(experiment_id, target.unit, target.artefact, scorer.name, judge, model)
        existing = engine.store.get_score(experiment_id, rid)
        if existing is not None and existing.error is None and not force:
            return existing
        out = ScoreOutput()
        error: str | None = None
        try:
            session = JudgeSession(callers[judge], scorer.name, out) if judge else None
            out = scorer.score(target, env, session)
        except Exception as exc:  # stored with the record (Results tab); other records continue
            log.warning("scorer %s failed on %s: %s", scorer.name, target.unit.unit_id, exc)
            error = f"{type(exc).__name__}: {str(exc)[:500]}"
        record = _record(target, scorer, rid, judge, out, error)
        engine.store.put_score(record)
        _account(engine, experiment_id, record)
        return record

    units = scored_units(doc, pilot)
    for index, unit in enumerate(units, start=1):
        target = target_for(engine, doc, unit)
        if target is None:
            continue
        target.seeds = spec.seeds
        for name in scorers or spec.scorers:
            scorer = SCORERS.get(name)
            if scorer is None:
                log.info("scorer %s is not available yet; skipped", name)
                continue
            if not scorer.applies(target):
                continue
            who = f"judges {', '.join(judge_ids)}" if scorer.judged and judge_ids else "deterministic"
            engine.progress(
                experiment_id,
                f"scoring unit {index}/{len(units)}: {scorer.name} ({who})",
                unit.unit_id,
                keys=keys,
            )
            if not scorer.judged:
                records.append(one(target, scorer, None))
                continue
            if not judge_ids:
                continue
            if over_budget():
                engine.set_status(
                    experiment_id, engine.get(experiment_id).status, "budget reached while scoring"
                )
                _report_judge_failures(engine, experiment_id, records, keys)
                return records
            with ThreadPoolExecutor(max_workers=len(judge_ids)) as pool:
                futures = [pool.submit(one, target, scorer, j) for j in judge_ids]
                per_judge = {j: f.result() for j, f in zip(judge_ids, futures, strict=True)}
            records.extend(per_judge.values())
            outputs = {
                j: ScoreOutput(values=r.values, decisions=r.decisions)
                for j, r in per_judge.items()
                if r.error is None
            }
            combined = scorer.combine(target.case, outputs)
            if combined is not None:
                rid = record_id(
                    experiment_id, unit, target.artefact, scorer.name, "majority", ",".join(judge_ids)
                )
                record = _record(target, scorer, rid, "majority", combined, None)
                engine.store.put_score(record)
                records.append(record)
    _report_judge_failures(engine, experiment_id, records, keys)
    return records


def judge_status(records: Sequence[ScoreRecord], judges: Sequence[str]) -> dict[str, dict[str, Any]]:
    """Valid and failed records per judge (D-067). A failed judge drops out of the majority and the headline,
    so the UI and the log must show it instead of a silent two-judge vote."""
    status: dict[str, dict[str, Any]] = {j: {"valid": 0, "failed": 0, "first_error": None} for j in judges}
    for r in records:
        if r.judge in (None, "majority"):
            continue
        entry = status.setdefault(str(r.judge), {"valid": 0, "failed": 0, "first_error": None})
        if r.error:
            entry["failed"] += 1
            entry["first_error"] = entry["first_error"] or r.error
        else:
            entry["valid"] += 1
    return status


def _report_judge_failures(
    engine: ExperimentEngine,
    experiment_id: str,
    records: Sequence[ScoreRecord],
    keys: dict[str, SecretStr] | None,
) -> None:
    for judge, s in judge_status(records, []).items():
        if s["failed"]:
            engine.progress(
                experiment_id,
                f"judge {judge}: {s['failed']} of {s['valid'] + s['failed']} records failed and are left out "
                f"of the majority and the headline; first error: {s['first_error']}",
                level="warning",
                keys=keys,
            )


def _account(engine: ExperimentEngine, experiment_id: str, record: ScoreRecord) -> None:
    from mal_copilot.evaluation.experiments import price

    fresh = [u for u in record.usage if not u.cached]
    if not fresh:
        return
    tokens = sum(u.input_tokens + u.output_tokens for u in fresh)
    costs = [price(engine.settings, u.model, u.input_tokens, u.output_tokens) for u in fresh]

    def change(doc: ExperimentDoc) -> None:
        doc.judge_tokens_used += tokens
        if all(c is not None for c in costs):
            doc.cost_used = (doc.cost_used or 0.0) + sum(c for c in costs if c is not None)

    engine.store.update(experiment_id, change)


def judge_calls_estimate(engine: ExperimentEngine, doc: ExperimentDoc, units: list[Unit]) -> dict[str, int]:
    """Estimated judge calls per judge for ``units`` (dry run, FR-14)."""
    spec = doc.manifest.spec
    calls = dict.fromkeys(spec.judges, 0)
    for unit in units:
        case = engine.cases.get(unit.case_id)
        target = Target(doc.id, unit, case, unit.artefact or "language", None)
        for name in spec.scorers:
            scorer = SCORERS.get(name)
            if scorer is None or not scorer.judged or not scorer.applies(target):
                continue
            for judge in calls:
                calls[judge] += scorer.judge_calls(case, engine.settings)
    return calls


def current_records(engine: ExperimentEngine, experiment_id: str, pilot: bool = False) -> list[ScoreRecord]:
    """Stored records that belong to the current units (records of replaced runs are left out)."""
    doc = engine.get(experiment_id)
    current = {(u.unit_id, u.run_id) for u in scored_units(doc, pilot)}
    stored: list[ScoreRecord] = engine.store.scores(experiment_id)
    return [r for r in stored if (r.unit_id, r.run_id) in current]
