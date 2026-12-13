"""Stage-3 copilot: analysis intent -> validated configuration -> simulation -> report (WP5).

::

    analysis intent ─▶ LLM: SimulationConfig (schema narrowed to language + instance)
                    ─▶ SimConfigValidator ─(fail)─▶ repair loop
                    ─(pass)─▶ ready for gate ── human approves the CONFIG ──▶
    run_simulation  ─▶ Monte Carlo engine (seeded, common random numbers) ─▶ metrics (code)
    write_report    ─▶ LLM prose with {{metric:..}} placeholders + cited decisions
                    ─▶ ReportValidator ─(fail)─▶ repair loop ─▶ rendered Markdown/HTML

The gate of stage 3 approves the configuration *before* execution. Simulation results, metrics and
the report are derived artifacts of the approved configuration (D-020). If the report reveals a
problem, the analyst overrides decisions or reopens the stage and re-runs.
"""

from __future__ import annotations

import json

from pydantic import ValidationError

from mal_copilot.errors import InvalidTransition, StageFailed
from mal_copilot.lco import ids
from mal_copilot.lco.adapters import PRIMARY_KIND
from mal_copilot.lco.assembler import assemble
from mal_copilot.lco.models import (
    ArtifactKind,
    CreatedBy,
    DecisionDraft,
    DesignDecision,
    StageId,
    StageStatus,
    ValidationResult,
)
from mal_copilot.stages.common.base import StageService
from mal_copilot.stages.common.language import LanguageView
from mal_copilot.stages.common.rationale import element_diff
from mal_copilot.stages.common.results import StageRunResult
from mal_copilot.stages.common.retry import RepairLoop
from mal_copilot.stages.stage2_instance.convert import from_toolbox_dict
from mal_copilot.stages.stage2_instance.models import InstanceSpec
from mal_copilot.stages.stage3_sim.adapter import SimulationAdapter
from mal_copilot.stages.stage3_sim.config_schema import SimulationConfig, build_config_schema, to_config
from mal_copilot.stages.stage3_sim.job import execute
from mal_copilot.stages.stage3_sim.linking import link_findings
from mal_copilot.stages.stage3_sim.report import AnalystReport, ReportValidator, render_markdown
from mal_copilot.validators.malc import schema_diagnostics
from mal_copilot.validators.sim_config import SimConfigValidator

CONFIG_SYSTEM_PROMPT = """You configure an attack simulation on an approved MAL instance model.
Translate the analyst's intent into a SimulationConfig:
- attackers[].entry_points: where the attacker starts (asset id + attack step of that asset's type).
- targets: the steps whose compromise the analyst cares about.
- defense_states: baseline defense settings that differ from the instance model, if the intent says so.
- variants: alternative defense settings to compare against the baseline (one per question
  "how does defense X change ...?"). Variants only list the changes.
- monte_carlo: iterations (e.g. 1000-5000), a fixed seed, and a time horizon.
- rationale_notes: explain non-obvious choices (about = asset id, 'asset.step' or variant name).
Use ONLY assets, steps and defenses that exist for the respective asset's type."""

REPORT_SYSTEM_PROMPT = """You write the analyst report of a MAL attack simulation.
STRICT RULES:
- Never write digits in the prose. Every number must be a placeholder {{metric:<key>}} using a key
  from METRICS (e.g. {{metric:baseline.inst:db01.exfiltrate.p_success}}). Refer to assets by their
  instance id or name, never by numbers.
- Explain WHY attacks succeed by citing the design decisions linked to the target (cited_decisions,
  e.g. ["D-003"]) - only decisions listed under LINKED DECISIONS of that target.
- Set about_target when a paragraph explains a specific target.
- Structure: Summary; Findings per target; Effect of defense variants; Limitations (open questions,
  gaps of the instance model)."""


class Stage3Service(StageService):
    stage = StageId.SIMULATION

    # ---- inputs ------------------------------------------------------------------------------

    def _approved_bytes(self, run_id: str, stage: StageId) -> bytes:
        lco = self.lco(run_id)
        digest = lco.current_digest(stage)
        artifact = lco.artifact(digest.based_on_artifact_id) if digest else None
        if artifact is None or lco.status(stage) != StageStatus.APPROVED:
            raise InvalidTransition(
                "PREV_STAGE_NOT_APPROVED", f"stage {stage.value} has no approved artifact"
            )
        return self.read(artifact)

    def inputs(self, run_id: str) -> tuple[str, LanguageView, str, InstanceSpec]:
        source = self._approved_bytes(run_id, StageId.DSL).decode("utf-8")
        view = LanguageView.from_source(source)
        instance_json = self._approved_bytes(run_id, StageId.INSTANCE).decode("utf-8")
        return source, view, instance_json, from_toolbox_dict(json.loads(instance_json), view)

    def current_config(self, run_id: str) -> SimulationConfig | None:
        artifact = self.latest(run_id, ArtifactKind.SIM_CONFIG)
        return SimulationConfig.model_validate_json(self.read(artifact)) if artifact else None

    # ---- configuration (primary artifact) ----------------------------------------------------

    def _store_config(
        self,
        run_id: str,
        view: LanguageView,
        spec: InstanceSpec,
        config: SimulationConfig,
        created_by: CreatedBy = "copilot",
    ) -> ValidationResult:
        data = config.model_dump_json(indent=2).encode()
        previous = self.latest(run_id, ArtifactKind.SIM_CONFIG)
        artifact = self.store(
            run_id,
            ArtifactKind.SIM_CONFIG,
            data,
            "application/json",
            "json",
            created_by,
            previous.artifact_id if previous else None,
        )
        validator = SimConfigValidator(
            view, spec, self.settings.sim_max_iterations, self.settings.sim_max_horizon
        )
        result = validator.validate(config, data)
        self.record(run_id, artifact, result)
        return result

    def _note_decisions(
        self, run_id: str, config: SimulationConfig, spec: InstanceSpec
    ) -> list[DecisionDraft]:
        """``rationale_notes`` -> decisions; affected elements resolved in code (unknown -> skipped)."""
        assets = {a.id for a in spec.assets}
        variants = {v.name: v for v in config.variants}
        primary = self.latest(run_id, ArtifactKind.SIM_CONFIG)
        drafts = []
        for note in config.rationale_notes:
            if note.about in assets:
                elements = [ids.instance_asset(note.about)]
            elif "." in note.about and note.about.split(".", 1)[0] in assets:
                asset, step = note.about.split(".", 1)
                elements = [ids.instance_step(asset, step)]
            elif note.about in variants:
                elements = sorted(
                    {ids.instance_asset(d.asset_id) for d in variants[note.about].defense_states}
                )
            else:
                continue
            if len(note.note) > self.settings.caps.rationale:
                continue
            drafts.append(
                DecisionDraft(
                    stage=self.stage,
                    summary=f"Simulation setting for {note.about}"[:200],
                    rationale=note.note,
                    affected_elements=elements,
                    origin="copilot_proposed",
                    source_artifact_id=primary.artifact_id if primary else None,
                )
            )
        return drafts

    def _result(
        self, run_id: str, passed: bool, attempts: int, diagnostics: list, decisions: list
    ) -> StageRunResult:
        lco = self.lco(run_id)
        primary = lco.latest_artifact(self.stage, PRIMARY_KIND[self.stage])
        return StageRunResult(
            run_id=run_id,
            stage=self.stage,
            status=lco.status(self.stage),
            passed=passed,
            attempts=attempts,
            primary_artifact_id=primary.artifact_id if primary else None,
            diagnostics=diagnostics,
            decision_ids=[d.decision_id for d in decisions],
        )

    def configure(
        self, run_id: str, intent: str, actor: str = "user", previous: SimulationConfig | None = None
    ) -> StageRunResult:
        self.ensure_started(run_id, actor)
        _, view, _, spec = self.inputs(run_id)
        task = f"ANALYSIS INTENT:\n{intent}\n"
        sections: tuple[tuple[str, str], ...] = ()
        if previous is not None:
            current_json = previous.model_dump_json(indent=1)
            task += f"\nCURRENT CONFIGURATION:\n{current_json}\nReturn the complete updated configuration."
            sections = (("current", current_json), ("instruction", intent))
        prompt = assemble(
            self.lco(run_id), self.blobs, self.stage, task, tokens_per_char=self.settings.tokens_per_char
        ).render()
        loop: RepairLoop = RepairLoop(
            self.llm,
            self.settings,
            run_id=run_id,
            stage=self.stage,
            system=CONFIG_SYSTEM_PROMPT,
            schema=build_config_schema(view, spec),
            evaluate=lambda proposal, attempt: self._store_config(run_id, view, spec, to_config(proposal)),
            sections=sections,
        )
        outcome = loop.run(prompt)
        decisions: list[DesignDecision] = []
        if outcome.passed and outcome.value is not None:
            config = to_config(outcome.value)
            drafts = self._note_decisions(run_id, config, spec)
            if previous is not None:  # refinement: one decision about the changed references
                adapter = SimulationAdapter()
                affected = element_diff(
                    adapter.elements(previous.model_dump_json().encode()),
                    adapter.elements(config.model_dump_json().encode()),
                )
                if affected:
                    drafts.append(
                        DecisionDraft(
                            stage=self.stage,
                            summary=f"Refinement: {intent}"[:200],
                            rationale=f"Requested by {actor}.",
                            affected_elements=affected,
                            origin="copilot_proposed",
                        )
                    )
            decisions, _ = self.persist_rationale(run_id, drafts, [])
        return self._result(run_id, outcome.passed, outcome.attempts, outcome.diagnostics, decisions)

    def refine(self, run_id: str, instruction: str, actor: str = "user") -> StageRunResult:
        previous = self.current_config(run_id)
        if previous is None:
            raise StageFailed("nothing to refine: configure the simulation first")
        return self.configure(run_id, instruction, actor, previous=previous)

    def submit_human_edit(
        self, run_id: str, config_json: dict | str, rationale: str | None = None, actor: str = "user"
    ) -> StageRunResult:
        self.ensure_started(run_id, actor)
        try:
            config = (
                SimulationConfig.model_validate_json(config_json)
                if isinstance(config_json, str)
                else SimulationConfig.model_validate(config_json)
            )
        except ValidationError as exc:
            return self._result(run_id, False, 1, schema_diagnostics(exc), [])
        _, view, _, spec = self.inputs(run_id)
        previous = self.current_config(run_id)
        adapter = SimulationAdapter()
        new_elements = adapter.elements(config.model_dump_json().encode())
        affected = (
            element_diff(adapter.elements(previous.model_dump_json().encode()), new_elements)
            if previous
            else sorted(new_elements)
        )
        result = self._store_config(run_id, view, spec, config, created_by="human")
        decisions: list[DesignDecision] = []
        if affected:
            decisions, _ = self.persist_rationale(
                run_id,
                [
                    DecisionDraft(
                        stage=self.stage,
                        summary=f"Manual configuration edit by {actor}"[:200],
                        rationale=rationale or "No rationale given.",
                        affected_elements=affected,
                        origin="human_directed",
                    )
                ],
                [],
            )
        return self._result(run_id, result.passed, 1, result.diagnostics, decisions)

    # ---- execution (after the gate) ----------------------------------------------------------

    def run_simulation(self, run_id: str) -> dict:
        """Execute the approved configuration and store ``sim_results`` + ``metrics``."""
        config_bytes = self._approved_bytes(run_id, StageId.SIMULATION)
        source, _, instance_json, _ = self.inputs(run_id)
        raw, metrics = execute(source, instance_json, config_bytes.decode("utf-8"))
        for kind, payload in ((ArtifactKind.SIM_RESULTS, raw), (ArtifactKind.METRICS, metrics)):
            previous = self.latest(run_id, kind)
            self.store(
                run_id,
                kind,
                json.dumps(payload, sort_keys=True).encode(),
                "application/json",
                "json",
                "copilot",
                previous.artifact_id if previous else None,
            )
        return metrics

    def metrics(self, run_id: str) -> dict:
        artifact = self.latest(run_id, ArtifactKind.METRICS)
        if artifact is None:
            raise StageFailed("no simulation results yet: run the simulation first")
        return json.loads(self.read(artifact))

    def findings(self, run_id: str) -> dict:
        _, view, _, spec = self.inputs(run_id)
        return link_findings(self.lco(run_id), self.metrics(run_id), view, spec)

    def write_report(self, run_id: str) -> StageRunResult:
        lco = self.lco(run_id)
        metrics, findings = self.metrics(run_id), self.findings(run_id)
        _, _, _, spec = self.inputs(run_id)
        config = SimulationConfig.model_validate_json(self._approved_bytes(run_id, StageId.SIMULATION))
        allowed = {a.id for a in spec.assets} | {a.name for a in spec.assets} | set(config.variant_names())
        allowed |= set(findings) | {k for k in metrics["flat"]}
        validator = ReportValidator(lco, metrics, findings, allowed)

        decision_text = {d.decision_id: f"{d.summary} — {d.rationale}" for d in lco.active_decisions()}
        task = "METRICS (use the keys in placeholders, never the numbers):\n" + "\n".join(
            f"{k} = {v}" for k, v in metrics["flat"].items()
        )
        for target, entry in findings.items():
            task += f"\n\nTARGET {target}\nFREQUENT PATHS:\n" + "\n".join(
                f"- [{p['variant']}] {' -> '.join(p['path'])}" for p in entry["paths"]
            )
            task += "\nLINKED DECISIONS:\n" + (
                "\n".join(f"- {d}: {decision_text[d]}" for d in entry["decisions"]) or "- none"
            )
        prompt = assemble(lco, self.blobs, self.stage, task + "\n\nWrite the report.").render()

        def evaluate(report: AnalystReport, attempt: int) -> ValidationResult:
            data = report.model_dump_json(indent=2).encode()
            previous = self.latest(run_id, ArtifactKind.ANALYST_REPORT)
            artifact = self.store(
                run_id,
                ArtifactKind.ANALYST_REPORT,
                data,
                "application/json",
                "json",
                "copilot",
                previous.artifact_id if previous else None,
            )
            result = validator.validate(report, data)
            self.record(run_id, artifact, result)
            return result

        loop: RepairLoop[AnalystReport] = RepairLoop(
            self.llm,
            self.settings,
            run_id=run_id,
            stage=self.stage,
            system=REPORT_SYSTEM_PROMPT,
            schema=AnalystReport,
            evaluate=evaluate,
            purpose="report",
        )
        outcome = loop.run(prompt)
        primary = self.latest(run_id, ArtifactKind.ANALYST_REPORT)
        return StageRunResult(
            run_id=run_id,
            stage=self.stage,
            status=self.lco(run_id).status(self.stage),
            passed=outcome.passed,
            attempts=outcome.attempts,
            primary_artifact_id=primary.artifact_id if primary else None,
            diagnostics=outcome.diagnostics,
        )

    def render_report(self, run_id: str, links: bool = True) -> str:
        """Markdown of the latest *validated* report (``links=False``: without linked decisions, D-054)."""
        lco = self.lco(run_id)
        reports = [
            a
            for a in lco.artifacts
            if a.kind == ArtifactKind.ANALYST_REPORT and a.validation and a.validation.passed
        ]
        if not reports:
            raise StageFailed("no validated report yet")
        report = AnalystReport.model_validate_json(self.read(max(reports, key=lambda a: a.version)))
        return render_markdown(report, self.metrics(run_id), self.findings(run_id), lco, links=links)
