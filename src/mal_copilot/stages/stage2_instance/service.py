"""Stage-2 copilot: from a system description to a conformant instance model (WP4).

::

    system description ─▶ inventory (cheap model, verbatim quotes)
                        ─▶ instance proposal (main model, schema derived from the language)
                        ─▶ ConformanceChecker + coverage ─(fail)─▶ repair loop
                        ─(pass)─▶ ready for gate; mapping notes ─▶ design decisions,
                                   gaps ─▶ open questions for the simulation stage

The approved language is the type system of this stage: the copilot may map real components only
onto existing asset types and must report a *gap* instead of inventing anything.
"""

from __future__ import annotations

import json
import logging

from pydantic import BaseModel, ValidationError

from mal_copilot.errors import StageFailed
from mal_copilot.lco import ids
from mal_copilot.lco.adapters import PRIMARY_KIND
from mal_copilot.lco.assembler import assemble
from mal_copilot.lco.caps import check_caps
from mal_copilot.lco.models import (
    ArtifactKind,
    CreatedBy,
    DecisionDraft,
    DesignDecision,
    GlossaryEntry,
    OpenQuestion,
    QuestionDraft,
    StageId,
    ValidationResult,
)
from mal_copilot.stages.common.base import StageService
from mal_copilot.stages.common.language import LanguageView
from mal_copilot.stages.common.rationale import draft_rationale
from mal_copilot.stages.common.results import StageRunResult
from mal_copilot.stages.common.retry import RepairLoop
from mal_copilot.stages.stage2_instance.convert import from_toolbox_dict, to_toolbox_json
from mal_copilot.stages.stage2_instance.dynamic_schema import build_instance_schema
from mal_copilot.stages.stage2_instance.inventory import extract_inventory
from mal_copilot.stages.stage2_instance.models import (
    AssetSpec,
    ComponentInventory,
    DefenseSetting,
    Gap,
    GapReport,
    InstanceSpec,
    LinkSpec,
    MappingNote,
)
from mal_copilot.validators.conformance import ConformanceChecker
from mal_copilot.validators.malc import schema_diagnostics

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You build an instance model of a concrete system in the Meta Attack Language (MAL).
The approved MAL language (ARTIFACT:DSL) is your type system:
- Map every inventory component to one or more assets of a CONCRETE asset type of the language
  (source_component = its component_id), or report it in gaps if no type fits. NEVER invent types.
- Links: source_id --field--> target_id, where field is an association field of the SOURCE asset's
  type (inherited fields included) and the target's type must match that field. Respect the
  multiplicities of the language.
- Defenses: set enabled=true only if the description states the countermeasure is in place.
- Asset ids: lower-case slugs. Add a mapping note for every non-obvious mapping (why this type?)."""


def instance_elements(spec: InstanceSpec) -> set[str]:
    return {ids.instance_asset(a.id) for a in spec.assets}


def changed_instance_elements(old: InstanceSpec, new: InstanceSpec) -> list[str]:
    """``inst:<id>`` of every asset that was added, removed or whose definition/links changed."""

    def definitions(spec: InstanceSpec) -> dict[str, str]:
        defs = {a.id: a.model_dump_json() for a in spec.assets}
        for link in sorted(spec.links, key=lambda x: (x.source_id, x.field, x.target_id)):
            for end in (link.source_id, link.target_id):
                defs[end] = defs.get(end, "") + link.model_dump_json()
        return defs

    a, b = definitions(old), definitions(new)
    return sorted(ids.instance_asset(k) for k in set(a) | set(b) if a.get(k) != b.get(k))


def _definition(asset: AssetSpec, components: dict[str, str]) -> str:
    component = components.get(asset.source_component, asset.source_component)
    return f"{asset.name}: {asset.type} representing {component}"


class Stage2Service(StageService):
    stage = StageId.INSTANCE

    # ---- inputs from stage 1 -----------------------------------------------------------------

    def language(self, run_id: str) -> LanguageView:
        lco = self.lco(run_id)
        digest = lco.current_digest(StageId.DSL)
        artifact = (
            lco.artifact(digest.based_on_artifact_id)
            if digest
            else lco.latest_artifact(StageId.DSL, PRIMARY_KIND[StageId.DSL])
        )
        if artifact is None:
            raise StageFailed("no approved language in this run")
        return LanguageView.from_source(self.read(artifact).decode("utf-8"))

    def current(self, run_id: str) -> tuple[InstanceSpec, GapReport] | None:
        model = self.latest(run_id, ArtifactKind.INSTANCE_MODEL)
        report = self.latest(run_id, ArtifactKind.GAP_REPORT)
        if model is None or report is None:
            return None
        data = json.loads(self.read(model))
        if "metadata" in data:  # mal-toolbox format
            spec = from_toolbox_dict(data, self.language(run_id))
        else:  # a failed attempt that could not be converted is stored as raw InstanceSpec
            spec = InstanceSpec.model_validate(data)
        return spec, GapReport.model_validate_json(self.read(report))

    # ---- storage + validation ----------------------------------------------------------------

    def _store_version(
        self,
        run_id: str,
        view: LanguageView,
        spec: InstanceSpec,
        report: GapReport,
        created_by: CreatedBy = "copilot",
    ) -> ValidationResult:
        checker = ConformanceChecker(view)
        try:
            data = to_toolbox_json(spec, view).encode()
        except Exception:
            # Not convertible: store the raw spec so the failing attempt stays auditable.
            data = spec.model_dump_json(indent=2).encode()
        prev_model = self.latest(run_id, ArtifactKind.INSTANCE_MODEL)
        prev_report = self.latest(run_id, ArtifactKind.GAP_REPORT)
        self.store(
            run_id,
            ArtifactKind.GAP_REPORT,
            report.model_dump_json(indent=2).encode(),
            "application/json",
            "json",
            created_by,
            prev_report.artifact_id if prev_report else None,
        )
        artifact = self.store(
            run_id,
            ArtifactKind.INSTANCE_MODEL,
            data,
            "application/json",
            "json",
            created_by,
            prev_model.artifact_id if prev_model else None,
        )
        result = checker.validate(spec, data, report)
        self.record(run_id, artifact, result)
        return result

    @staticmethod
    def _split(proposal: BaseModel, inventory: ComponentInventory) -> tuple[InstanceSpec, GapReport]:
        raw = proposal.model_dump(mode="json")
        spec = InstanceSpec(
            assets=[
                AssetSpec(**{**a, "defenses": [DefenseSetting(**d) for d in a["defenses"]]})
                for a in raw["assets"]
            ],
            links=[LinkSpec(**link) for link in raw["links"]],
        )
        report = GapReport(
            inventory=inventory.components,
            gaps=[Gap(**g) for g in raw["gaps"]],
            mapping_notes=[MappingNote(**n) for n in raw["mapping_notes"]],
        )
        return spec, report

    def _result(
        self, run_id: str, passed: bool, attempts: int, diagnostics: list, decisions: list, questions: list
    ) -> StageRunResult:
        lco = self.lco(run_id)
        primary = lco.latest_artifact(self.stage, ArtifactKind.INSTANCE_MODEL)
        return StageRunResult(
            run_id=run_id,
            stage=self.stage,
            status=lco.status(self.stage),
            passed=passed,
            attempts=attempts,
            primary_artifact_id=primary.artifact_id if primary else None,
            diagnostics=diagnostics,
            decision_ids=[d.decision_id for d in decisions],
            question_ids=[q.question_id for q in questions],
        )

    def _mapping_rationale(self, run_id: str, spec: InstanceSpec, report: GapReport) -> tuple[list, list]:
        """Mapping notes -> decisions (elements computed in code); gaps -> open questions."""
        primary = self.latest(run_id, ArtifactKind.INSTANCE_MODEL)
        drafts, questions = [], []
        for note in report.mapping_notes:
            asset = spec.asset(note.asset_id)
            if asset is None:
                continue
            draft = DecisionDraft(
                stage=self.stage,
                summary=f"{asset.name} ({asset.id}) modelled as {asset.type}"[:200],
                rationale=note.note,
                affected_elements=[ids.instance_asset(asset.id), ids.asset_type(asset.type)],
                origin="copilot_proposed",
                source_artifact_id=primary.artifact_id if primary else None,
            )
            if check_caps(draft, self.settings.caps):
                log.warning("mapping note for %s exceeds caps; not recorded", asset.id)
                continue
            drafts.append(draft)
        names = {c.component_id: c.name for c in report.inventory}
        for gap in report.gaps:
            text = (
                f"'{names.get(gap.component, gap.component)}' is not represented in the instance model "
                f"({gap.reason}); results exclude attacks through it."
            )[: self.settings.caps.question]
            questions.append(
                QuestionDraft(raised_in_stage=self.stage, target_stage=StageId.SIMULATION, text=text)
            )
        return self.persist_rationale(run_id, drafts, questions)

    # ---- operations --------------------------------------------------------------------------

    def generate(self, run_id: str, description: str, actor: str = "user") -> StageRunResult:
        self.ensure_started(run_id, actor)  # the protocol enforces an approved, digested stage 1
        view = self.language(run_id)
        inventory = extract_inventory(self.llm, self.settings, run_id=run_id, description=description)
        task = (
            f"SYSTEM DESCRIPTION:\n{description}\n\nCOMPONENT INVENTORY:\n"
            + "\n".join(f"- {c.component_id}: {c.name} - {c.description}" for c in inventory.components)
            + "\n\nCreate the instance model."
        )
        prompt = assemble(
            self.lco(run_id), self.blobs, self.stage, task, tokens_per_char=self.settings.tokens_per_char
        ).render()
        schema = build_instance_schema(view)
        loop: RepairLoop = RepairLoop(
            self.llm,
            self.settings,
            run_id=run_id,
            stage=self.stage,
            system=SYSTEM_PROMPT,
            schema=schema,
            evaluate=lambda proposal, attempt: self._store_version(
                run_id, view, *self._split(proposal, inventory)
            ),
        )
        outcome = loop.run(prompt)
        decisions: list[DesignDecision] = []
        questions: list[OpenQuestion] = []
        if outcome.passed and outcome.value is not None:
            spec, report = self._split(outcome.value, inventory)
            decisions, questions = self._mapping_rationale(run_id, spec, report)
        return self._result(
            run_id, outcome.passed, outcome.attempts, outcome.diagnostics, decisions, questions
        )

    def refine(self, run_id: str, instruction: str, actor: str = "user") -> StageRunResult:
        """Regenerate the instance model with an analyst instruction; decisions from the diff."""
        self.ensure_started(run_id, actor)
        current = self.current(run_id)
        if current is None:
            raise StageFailed("nothing to refine: generate an instance model first")
        old_spec, old_report = current
        view = self.language(run_id)
        inventory = ComponentInventory(components=old_report.inventory)
        task = (
            f"CURRENT INSTANCE MODEL:\n{old_spec.model_dump_json(indent=1)}\n\nCURRENT GAPS:\n"
            f"{json.dumps([g.model_dump() for g in old_report.gaps])}\n\nCOMPONENT INVENTORY:\n"
            + "\n".join(f"- {c.component_id}: {c.name}" for c in inventory.components)
            + f"\n\nINSTRUCTION OF THE ANALYST:\n{instruction}\nReturn the complete updated instance model."
        )
        prompt = assemble(self.lco(run_id), self.blobs, self.stage, task).render()
        loop: RepairLoop = RepairLoop(
            self.llm,
            self.settings,
            run_id=run_id,
            stage=self.stage,
            system=SYSTEM_PROMPT,
            schema=build_instance_schema(view),
            evaluate=lambda proposal, attempt: self._store_version(
                run_id, view, *self._split(proposal, inventory)
            ),
        )
        outcome = loop.run(prompt)
        decisions: list[DesignDecision] = []
        if outcome.passed and outcome.value is not None:
            spec, report = self._split(outcome.value, inventory)
            affected = changed_instance_elements(old_spec, spec)
            notes = {n.asset_id: n.note for n in report.mapping_notes}
            rationale = " ".join(
                notes[a.removeprefix("inst:")] for a in affected if a.removeprefix("inst:") in notes
            )
            if affected:
                primary = self.latest(run_id, ArtifactKind.INSTANCE_MODEL)
                draft = DecisionDraft(
                    stage=self.stage,
                    summary=f"Refinement: {instruction}"[:200],
                    rationale=(rationale or f"Requested by {actor}.")[: self.settings.caps.rationale],
                    affected_elements=affected,
                    origin="copilot_proposed",
                    source_artifact_id=primary.artifact_id if primary else None,
                )
                decisions, _ = self.persist_rationale(run_id, [draft], [])
        return self._result(run_id, outcome.passed, outcome.attempts, outcome.diagnostics, decisions, [])

    def submit_human_edit(
        self, run_id: str, spec_json: dict | str, rationale: str | None = None, actor: str = "user"
    ) -> StageRunResult:
        self.ensure_started(run_id, actor)
        try:
            spec = (
                InstanceSpec.model_validate_json(spec_json)
                if isinstance(spec_json, str)
                else InstanceSpec.model_validate(spec_json)
            )
        except ValidationError as exc:
            return self._result(run_id, False, 1, schema_diagnostics(exc), [], [])
        current = self.current(run_id)
        report = current[1] if current else GapReport(inventory=[], gaps=[])
        affected = changed_instance_elements(current[0], spec) if current else sorted(instance_elements(spec))
        result = self._store_version(run_id, self.language(run_id), spec, report, created_by="human")
        decisions: list[DesignDecision] = []
        if affected:
            drafted, assumptions = False, []
            if not rationale:
                draft = draft_rationale(
                    self.llm,
                    self.settings,
                    run_id=run_id,
                    stage=self.stage,
                    change_description=f"Changed instance assets: {', '.join(affected)}",
                )
                rationale, assumptions, drafted = draft.rationale, draft.assumptions, True
            primary = self.latest(run_id, ArtifactKind.INSTANCE_MODEL)
            decisions, _ = self.persist_rationale(
                run_id,
                [
                    DecisionDraft(
                        stage=self.stage,
                        summary=f"Manual edit by {actor} ({len(affected)} assets)"[:200],
                        rationale=rationale,
                        assumptions=assumptions,
                        affected_elements=affected,
                        origin="human_directed",
                        rationale_drafted_by_llm=drafted,
                        source_artifact_id=primary.artifact_id if primary else None,
                    )
                ],
                [],
            )
        return self._result(run_id, result.passed, 1, result.diagnostics, decisions, [])

    def before_approve(self, run_id: str) -> None:
        """Glossary of the instance assets - deterministic, no LLM needed."""
        current = self.current(run_id)
        primary = self.latest(run_id, ArtifactKind.INSTANCE_MODEL)
        if current is None or primary is None:
            return
        spec, report = current
        components = {c.component_id: c.name for c in report.inventory}
        cap = self.settings.caps.glossary_def
        entries = [
            GlossaryEntry(
                stage=self.stage,
                element=ids.instance_asset(a.id),
                kind="instance_asset",
                definition=_definition(a, components)[:cap],
                source_artifact_id=primary.artifact_id,
            )
            for a in spec.assets
        ]
        self.repo.replace_glossary(run_id, self.stage, entries)
