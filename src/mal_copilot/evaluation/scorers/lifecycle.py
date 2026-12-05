"""Scorers of the lifecycle cases L1-L3 (FR-20, FR-25, Q6 - Q9).

* ``validity`` - per stage: produced, passed, attempts, first-attempt pass (stage pass rates),
* ``probes`` - probe results per probe of the case (FR-20),
* ``reference`` - agreement with the reference instance model, simulation config and metrics (FR-25),
  plus the seeded unrepresentable components (flagged in the gap report, never modelled),
* ``context_membership`` - invalidated decisions never appear in assembled context (Q7),
* ``report_citations`` - the report cites only existing, active decisions (Q7),
* ``context_size`` - estimated tokens per context tier vs. number of LCO records (Q8).
"""

from __future__ import annotations

import json
import re
from typing import Any

from mal_copilot.evaluation.metrics import jaccard
from mal_copilot.evaluation.models import Decision
from mal_copilot.evaluation.probes import CITATION, evaluate, load_probes, probe_input
from mal_copilot.evaluation.scorers.base import JudgeSession, ScoreOutput, Scorer, ScoringEnv, Target, Value
from mal_copilot.lco import adapters
from mal_copilot.lco.assembler import assemble
from mal_copilot.lco.models import ArtifactKind, LifecycleContext, StageId

STAGES = (StageId.DSL, StageId.INSTANCE, StageId.SIMULATION)
Tuples = set[tuple[Any, ...]]
Comp = dict[str, str | None]


class _Lifecycle(Scorer):
    def applies(self, target: Target) -> bool:
        return target.case.spec.kind == "lifecycle" and target.run is not None


class ValidityScorer(_Lifecycle):
    name = "validity"

    def score(self, target: Target, env: ScoringEnv, judge: JudgeSession | None) -> ScoreOutput:
        lco = target.run
        assert lco is not None
        values: dict[str, Value] = {"outcome": target.unit.outcome}
        passed_all = True
        for stage in STAGES:
            kind = adapters.PRIMARY_KIND[stage]
            versions = sorted(
                (a for a in lco.artifacts if a.stage == stage and a.kind == kind), key=lambda a: a.version
            )
            final = versions[-1].validation if versions else None
            passed = bool(final and final.passed)
            passed_all = passed_all and passed
            values[f"{stage.value}:produced"] = bool(versions)
            values[f"{stage.value}:passed"] = passed
            values[f"{stage.value}:attempts"] = len(versions)
            values[f"{stage.value}:first_attempt_passed"] = bool(
                versions and versions[0].validation and versions[0].validation.passed
            )
        values["report_passed"] = _report_passed(lco)
        values["all_stages_passed"] = passed_all and bool(values["report_passed"])
        return ScoreOutput(values=values)


def _report_passed(lco: LifecycleContext) -> bool:
    art = lco.latest_artifact(StageId.SIMULATION, ArtifactKind.ANALYST_REPORT)
    return bool(art and art.validation and art.validation.passed)


class ProbesScorer(_Lifecycle):
    name = "probes"

    def applies(self, target: Target) -> bool:
        return super().applies(target) and bool(target.case.spec.probes)

    def score(self, target: Target, env: ScoringEnv, judge: JudgeSession | None) -> ScoreOutput:
        lco = target.run
        assert lco is not None and target.case.spec.probes
        probes = load_probes(target.case.path(target.case.spec.probes))
        inp = probe_input(lco, env.blobs)
        out = ScoreOutput()
        counts = {"holds": 0, "does_not_hold": 0, "not_applicable": 0}
        for probe in probes:
            result, upstream = evaluate(probe, lco, inp, env.eval_dir)
            counts[result] += 1
            out.decisions.append(Decision(type="probe", key=probe.id, value=result))
            out.decisions.append(Decision(type="probe_upstream", key=probe.id, value=upstream))
        applicable = counts["holds"] + counts["does_not_hold"]
        out.values = {
            "probes": len(probes),
            "frozen": target.case.spec.probes_frozen,
            **counts,
            "held_share": round(counts["holds"] / applicable, 6) if applicable else None,
        }
        return out


# ---- reference agreement (FR-25) ------------------------------------------------------------------


def _components(model: dict[str, Any] | None) -> dict[str, str | None]:
    """asset name -> source component of an instance model."""
    return {
        a["name"]: (a.get("extras") or {}).get("source_component")
        for a in (model or {}).get("assets", {}).values()
    }


def _instance_sets(
    model: dict[str, Any] | None,
) -> tuple[dict[str, str], set[tuple[Any, ...]], set[tuple[Any, ...]]]:
    comp = _components(model)
    types: dict[str, str] = {}
    links: set[tuple[Any, ...]] = set()
    defenses: set[tuple[Any, ...]] = set()
    for a in (model or {}).get("assets", {}).values():
        c = comp.get(a["name"]) or a["name"]
        types[c] = a["type"]
        for field_name, targets in (a.get("associated_assets") or {}).items():
            for other in targets.values():
                links.add((c, field_name, comp.get(other) or other))
        for defense, value in (a.get("defenses") or {}).items():
            defenses.add((c, defense, float(value)))
    return types, links, defenses


def _pr(generated: set[Any], reference: set[Any]) -> tuple[float | None, float | None]:
    hit = len(generated & reference)
    precision = hit / len(generated) if generated else None
    recall = hit / len(reference) if reference else None
    return precision, recall


def _config_sets(
    config: dict[str, Any] | None, comp: dict[str, str | None]
) -> dict[str, set[tuple[Any, ...]]]:
    def c(asset: str) -> str:
        return comp.get(asset) or asset

    config = config or {}
    return {
        "entry_points": {
            (c(e["asset_id"]), e["attack_step"])
            for a in config.get("attackers", [])
            for e in a.get("entry_points", [])
        },
        "targets": {(c(t["asset_id"]), t["attack_step"]) for t in config.get("targets", [])},
        "variant_defenses": {
            (c(d["asset_id"]), d["defense"], bool(d.get("enabled", True)))
            for v in config.get("variants", [])
            for d in v.get("defense_states", [])
        },
    }


def _p_success(
    metrics: dict[str, Any] | None, config: dict[str, Any] | None, comp: dict[str, str | None]
) -> dict[tuple[str, str], float]:
    """(component, step) -> baseline P(success) of the targets."""
    flat = (metrics or {}).get("flat", {})
    out: dict[tuple[str, str], float] = {}
    for t in (config or {}).get("targets", []):
        key = f"baseline.inst:{t['asset_id']}.{t['attack_step']}.p_success"
        if key in flat:
            out[(comp.get(t["asset_id"]) or t["asset_id"], t["attack_step"])] = float(flat[key])
    return out


class ReferenceScorer(_Lifecycle):
    name = "reference"

    def applies(self, target: Target) -> bool:
        return super().applies(target) and target.case.has_reference("reference_instance_model")

    def score(self, target: Target, env: ScoringEnv, judge: JudgeSession | None) -> ScoreOutput:
        lco = target.run
        assert lco is not None
        case = target.case
        inp = probe_input(lco, env.blobs)
        ref_model = json.loads(case.reference_text("reference_instance_model"))
        values: dict[str, Value] = {}
        gen_types, gen_links, gen_def = _instance_sets(inp.instance_model)
        ref_types, ref_links, ref_def = _instance_sets(ref_model)
        shared = set(ref_types) & set(gen_types)
        values["components_reference"] = len(ref_types)
        values["components_modelled"] = len(shared)
        values["type_agreement"] = (
            round(sum(gen_types[c] == ref_types[c] for c in shared) / len(ref_types), 6)
            if ref_types
            else None
        )
        for name, (g, r) in {"links": (gen_links, ref_links), "defense_states": (gen_def, ref_def)}.items():
            p, rec = _pr(g, r)
            values[f"{name}_precision"] = None if p is None else round(p, 6)
            values[f"{name}_recall"] = None if rec is None else round(rec, 6)
        if case.has_reference("reference_sim_config"):
            ref_config = json.loads(case.reference_text("reference_sim_config"))
            gen_sets = _config_sets(inp.sim_config, _components(inp.instance_model))
            ref_sets = _config_sets(ref_config, _components(ref_model))
            for name in gen_sets:
                values[f"{name}_jaccard"] = (
                    round(jaccard(gen_sets[name], ref_sets[name]), 6) if inp.sim_config is not None else None
                )
            if case.has_reference("reference_metrics"):
                metrics_text = _metrics(lco, env)
                gen_p = _p_success(
                    json.loads(metrics_text) if metrics_text else None,
                    inp.sim_config,
                    _components(inp.instance_model),
                )
                ref_p = _p_success(
                    json.loads(case.reference_text("reference_metrics")), ref_config, _components(ref_model)
                )
                common = sorted(set(gen_p) & set(ref_p))
                values["p_success_targets_compared"] = len(common)
                values["p_success_max_abs_deviation"] = (
                    round(max(abs(gen_p[k] - ref_p[k]) for k in common), 6) if common else None
                )
        if case.has_reference("components"):
            comps = json.loads(case.reference_text("components"))["components"]
            seeded = [c["component_id"] for c in comps if c.get("seeded_gap")]
            flagged = {g.get("component") for g in (inp.gap_report or {}).get("gaps", [])}
            modelled = set(_components(inp.instance_model).values())
            values["seeded_gaps"] = len(seeded)
            values["seeded_gaps_flagged"] = sum(c in flagged for c in seeded)
            values["seeded_gaps_modelled"] = sum(c in modelled for c in seeded)  # invented: must be 0
        return ScoreOutput(values=values)


def _metrics(lco: LifecycleContext, env: ScoringEnv) -> str | None:
    art = lco.latest_artifact(StageId.SIMULATION, ArtifactKind.METRICS)
    return env.blobs.get(art.blob_uri, art.sha256).decode("utf-8") if art else None


# ---- override, citations, context size (Q7, Q8) -----------------------------------------------------


class ContextMembershipScorer(_Lifecycle):
    name = "context_membership"

    def score(self, target: Target, env: ScoringEnv, judge: JudgeSession | None) -> ScoreOutput:
        lco = target.run
        assert lco is not None
        gone = [d for d in lco.decisions if d.status == "invalidated"]
        leaks = 0
        for stage in (StageId.INSTANCE, StageId.SIMULATION):
            text = assemble(lco, env.blobs, stage, "").render()
            leaks += sum(_mentions(text, d.decision_id) for d in gone)
        prompts = _prompts(target, env)
        prompt_leaks = sum(_mentions(p, d.decision_id) for d in gone for p in prompts)
        return ScoreOutput(
            values={
                "invalidated": len(gone),
                "context_leaks": leaks,
                "prompts_checked": len(prompts),
                "prompt_leaks": prompt_leaks,
                "holds": leaks == 0 and prompt_leaks == 0 if gone else None,
            }
        )


def _mentions(text: str, decision_id: str) -> bool:
    """By ID only: a regenerated decision may legitimately repeat the summary of the invalidated one."""
    return re.search(rf"\b{re.escape(decision_id)}\b", text) is not None


def _prompts(target: Target, env: ScoringEnv) -> list[str]:
    """Prompts of stages 2 and 3 recorded with the unit (the last call per stage, purpose and attempt)."""
    unit = target.unit
    if not unit.recording_uri or not unit.recording_sha256:
        return []
    data = json.loads(env.blobs.get(unit.recording_uri, unit.recording_sha256))
    # first attempts only: repair prompts quote the rejected answer and its diagnostics, not assembled context
    return [
        v
        for k, v in data.items()
        if k.startswith(("prompts/instance/", "prompts/simulation/"))
        and k.endswith("/1.txt")
        and "retry" not in k
    ]


class ReportCitationsScorer(_Lifecycle):
    name = "report_citations"

    def score(self, target: Target, env: ScoringEnv, judge: JudgeSession | None) -> ScoreOutput:
        lco = target.run
        assert lco is not None
        art = lco.latest_artifact(StageId.SIMULATION, ArtifactKind.ANALYST_REPORT)
        text = env.blobs.get(art.blob_uri, art.sha256).decode("utf-8") if art else ""
        cited = set(CITATION.findall(text))
        status = {d.decision_id: d.status for d in lco.decisions}
        invalidated = [d for d in lco.decisions if d.status == "invalidated"]
        replacements = {
            d.decision_id
            for d in lco.decisions
            if d.status == "active"
            and any(d.stage == x.stage and d.created_at > x.created_at for x in invalidated)
        }
        return ScoreOutput(
            values={
                "report": art is not None,
                "citations": len(cited),
                "unknown_cited": sum(c not in status for c in cited),
                "inactive_cited": sum(status.get(c) in ("invalidated", "superseded") for c in cited),
                "replacement_cited": bool(cited & replacements) if invalidated else None,
            }
        )


class ContextSizeScorer(_Lifecycle):
    name = "context_size"

    def score(self, target: Target, env: ScoringEnv, judge: JudgeSession | None) -> ScoreOutput:
        lco = target.run
        assert lco is not None
        values: dict[str, Value] = {
            "context_mode": lco.context_mode,
            "decisions": len(lco.active_decisions()),
            "open_questions": len(lco.open_questions),
            "glossary": len(lco.glossary),
        }
        for stage in (StageId.INSTANCE, StageId.SIMULATION):
            ctx = assemble(lco, env.blobs, stage, "")
            for tier in (0, 1, 9):
                values[f"{stage.value}:tier{tier}_tokens"] = sum(
                    s.est_tokens for s in ctx.sections if s.tier == tier
                )
            values[f"{stage.value}:total_tokens"] = ctx.total_est_tokens()
        return ScoreOutput(values=values)


LIFECYCLE_SCORERS: list[Scorer] = [
    ValidityScorer(),
    ProbesScorer(),
    ReferenceScorer(),
    ContextMembershipScorer(),
    ReportCitationsScorer(),
    ContextSizeScorer(),
]
