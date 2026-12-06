"""Stage-1 copilot: from unstructured security text to a compilable MAL language (WP3).

Workflow of :meth:`Stage1Service.generate` (cf. Fig. 4 of the MAL-LLM paper, extended by the LCO)::

    prompt + documents ─▶ (RAG enrichment) ─▶ LLM: MALModel JSON ─▶ transpile ─▶ .mal
          ─▶ MalcValidator ─(fail)─▶ repair loop ─▶ ...
                          ─(pass)─▶ stage ready for gate
          ─▶ rationale extraction (decisions, open questions)   [cheap model]

With a base language (D-042, :mod:`~mal_copilot.stages.stage1_dsl.base_language`) the run's
``mal_json`` holds only the extension; every stored ``mal_source`` is the extension followed by the
flattened base, so the validator and the later stages see one self-contained language.

Every attempt is stored as a new version of ``mal_json`` and ``mal_source`` with its validation
result, so the complete generation history is part of the LCO. The stage never approves itself:
:meth:`approve` must be called by a human (API/CLI), after which the glossary and the digest are
written and stage 2 may start.
"""

from __future__ import annotations

import json
from pathlib import PurePath
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from mal_copilot.errors import StageFailed
from mal_copilot.lco.assembler import assemble
from mal_copilot.lco.ids import new_uuid
from mal_copilot.lco.models import (
    ArtifactKind,
    AttachmentRef,
    CreatedBy,
    DecisionDraft,
    DesignDecision,
    OpenQuestion,
    StageId,
    UserIntent,
    ValidationResult,
    utcnow,
)
from mal_copilot.llm.base import CallContext
from mal_copilot.stages.common import images
from mal_copilot.stages.common.base import StageService
from mal_copilot.stages.common.change_request import ChangeRequest
from mal_copilot.stages.common.glossary import build_glossary
from mal_copilot.stages.common.rationale import draft_rationale, extract_rationale
from mal_copilot.stages.common.results import StageRunResult
from mal_copilot.stages.common.retry import PatchOperation, RepairLoop, apply_patch
from mal_copilot.stages.stage1_dsl import prompts, rag
from mal_copilot.stages.stage1_dsl.base_language import BaseLanguage, HttpGet, import_base_language
from mal_copilot.stages.stage1_dsl.elements import changed_elements, described_elements, model_elements
from mal_copilot.stages.stage1_dsl.ingest import extract_text, media_type
from mal_copilot.stages.stage1_dsl.mal_schema import MALModel
from mal_copilot.stages.stage1_dsl.transpile import json_to_mal
from mal_copilot.validators.malc import MalcValidator, schema_diagnostics


class ProposedChangeDecision(BaseModel):
    summary: str
    rationale: str
    assumptions: list[str] = Field(default_factory=list)


class ProposedAnswer(BaseModel):
    question_id: str
    answer: str


class RefineProposal(BaseModel):
    operations: list[PatchOperation]
    decisions: list[ProposedChangeDecision]
    answered_questions: list[ProposedAnswer] = Field(default_factory=list)


class Stage1Service(StageService):
    stage = StageId.DSL

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._base_cache: dict[str, BaseLanguage] = {}

    @property
    def validator(self) -> MalcValidator:
        return MalcValidator(self.settings.malc_path, self.settings.malc_timeout_s)

    # ---- base language (D-042) -------------------------------------------------------------------

    def base_language(self, run_id: str) -> BaseLanguage | None:
        ref = self.repo.get_run(run_id).user_intent.base_language
        if ref is None:
            return None
        if ref.flattened_sha256 not in self._base_cache:  # compiled once per service and base
            self._base_cache[ref.flattened_sha256] = BaseLanguage.load(ref, self.blobs)
        return self._base_cache[ref.flattened_sha256]

    def render(self, run_id: str, model: MALModel) -> str:
        """``.mal`` source of ``model`` - with the run's base language appended, if there is one."""
        base = self.base_language(run_id)
        return json_to_mal(model, (base.label, base.flattened) if base else None)

    def system_prompt(self, run_id: str, refine: bool = False) -> str:
        system = prompts.REFINE_SYSTEM_PROMPT if refine else prompts.SYSTEM_PROMPT
        base = self.base_language(run_id)
        if base is not None:
            system += prompts.base_language_block(base.summary(self.settings.base_language_prompt_max_chars))
        return system

    def _base_note(self, run_id: str) -> str:
        base = self.base_language(run_id)
        return f" (extension of the base language {base.label})" if base else ""

    def valid_elements(self, run_id: str, model: MALModel) -> set[str]:
        """Elements a decision may reference: the generated ones and those of the base."""
        base = self.base_language(run_id)
        return model_elements(model) | (base.elements() if base else set())

    # ---- artifacts -----------------------------------------------------------------------------

    def current_model(self, run_id: str) -> MALModel | None:
        artifact = self.latest(run_id, ArtifactKind.MAL_JSON)
        return MALModel.model_validate_json(self.read(artifact)) if artifact else None

    def current_source(self, run_id: str) -> str | None:
        artifact = self.latest(run_id, ArtifactKind.MAL_SOURCE)
        return self.read(artifact).decode("utf-8") if artifact else None

    def _store_version(
        self, run_id: str, model: MALModel, created_by: CreatedBy = "copilot"
    ) -> ValidationResult:
        """Store ``model`` as new ``mal_json`` + ``mal_source`` versions and validate the source."""
        source = self.render(run_id, model)
        prev_json = self.latest(run_id, ArtifactKind.MAL_JSON)
        prev_src = self.latest(run_id, ArtifactKind.MAL_SOURCE)
        self.store(
            run_id,
            ArtifactKind.MAL_JSON,
            model.model_dump_json(indent=2).encode(),
            "application/json",
            "json",
            created_by,
            prev_json.artifact_id if prev_json else None,
        )
        artifact = self.store(
            run_id,
            ArtifactKind.MAL_SOURCE,
            source.encode("utf-8"),
            "text/x-mal",
            "mal",
            created_by,
            prev_src.artifact_id if prev_src else None,
        )
        result = self.validator.validate(source)
        self.record(run_id, artifact, result)
        return result

    def _result(
        self,
        run_id: str,
        outcome_passed: bool,
        attempts: int,
        diagnostics: list,
        decisions: list,
        questions: list,
        message: str = "",
    ) -> StageRunResult:  # noqa: E501
        lco = self.lco(run_id)
        primary = lco.latest_artifact(self.stage, ArtifactKind.MAL_SOURCE)
        return StageRunResult(
            run_id=run_id,
            stage=self.stage,
            status=lco.status(self.stage),
            passed=outcome_passed,
            attempts=attempts,
            primary_artifact_id=primary.artifact_id if primary else None,
            diagnostics=diagnostics,
            decision_ids=[d.decision_id for d in decisions],
            question_ids=[q.question_id for q in questions],
            message=message,
        )

    def _loop(self, run_id: str, system: str) -> RepairLoop[MALModel]:
        return RepairLoop(
            self.llm,
            self.settings,
            run_id=run_id,
            stage=self.stage,
            system=system,
            schema=MALModel,
            evaluate=lambda model, attempt: self._store_version(run_id, model),
            max_output_tokens=self.settings.llm_max_output_tokens_language,
        )

    # ---- operations ----------------------------------------------------------------------------

    def _document_text(self, run_id: str, name: str, data: bytes) -> str:
        """Text of an attachment; an image contributes its (possibly corrected) description."""
        if images.sniff(data) is None and not images.is_image_name(name):
            return extract_text(name, data)
        description = self.describe_image(run_id, name, data)  # reuses a reviewed description
        current = self.lco(run_id).current_image_description(self.stage, description.sha256)
        text = current.text if current is not None else description.text
        return f"(image, described as text; check the description in the UI)\n{text}"

    def create_run(
        self,
        prompt: str,
        files: list[tuple[str, bytes]] | None = None,
        name: str | None = None,
        base_language_url: str | None = None,
        http_get: HttpGet | None = None,
        project_id: str | None = None,
    ) -> str:
        """Create a run whose user intent is ``prompt`` verbatim plus the uploaded files.

        ``base_language_url`` (a GitHub link) imports an existing MAL language as the base (D-042);
        an import failure raises ``BaseLanguageError`` and no run is created.
        """
        run_id = new_uuid()
        base = (
            import_base_language(base_language_url, self.settings, self.blobs, run_id, http_get)
            if base_language_url and base_language_url.strip()
            else None
        )
        attachments = []
        for filename, data in files or []:
            ref = self.blobs.put(
                run_id, None, data, media_type(filename), PurePath(filename).suffix.lstrip(".") or "bin"
            )
            attachments.append(
                AttachmentRef(
                    filename=filename,
                    blob_uri=ref.uri,
                    sha256=ref.sha256,
                    size_bytes=ref.size_bytes,
                    media_type=ref.media_type,
                )
            )
        intent = UserIntent(text=prompt, attachments=attachments, base_language=base, created_at=utcnow())
        return self.repo.create_run(
            intent, run_id=run_id, name=name, context_mode=self.settings.context_mode, project_id=project_id
        )

    def generate(
        self,
        prompt: str,
        files: list[tuple[str, bytes]] | None = None,
        run_id: str | None = None,
        actor: str = "user",
    ) -> StageRunResult:
        """Generate a language from ``prompt`` (+ files) - the original MAL-LLM capability."""
        files = files or []
        run_id = run_id or self.create_run(prompt, files)
        self.ensure_started(run_id, actor)

        documents = "\n\n".join(
            f"--- {name} ---\n{self._document_text(run_id, name, data)}" for name, data in files
        )
        knowledge = "\n\n".join(rag.retrieve(self.settings.rag_index_path, prompt, self.settings.rag_top_k))
        if self.base_language(run_id) is not None:
            prompt_text = prompt + "\n\n(Build the language as an extension of the base language.)"
        else:
            prompt_text = prompt
        user_prompt = prompts.USER_PROMPT_TEMPLATE.format(
            prompt=prompt_text,
            documents=prompts.DOCUMENTS_BLOCK.format(text=documents) if documents else "",
            knowledge=prompts.KNOWLEDGE_BLOCK.format(text=knowledge) if knowledge else "",
        )
        outcome = self._loop(run_id, self.system_prompt(run_id)).run(user_prompt)
        decisions: list[DesignDecision] = []
        questions: list[OpenQuestion] = []
        if outcome.passed and outcome.value is not None:
            primary = self.latest(run_id, ArtifactKind.MAL_SOURCE)
            assert primary is not None
            drafts, qdrafts = extract_rationale(
                self.llm,
                self.settings,
                run_id=run_id,
                stage=self.stage,
                material=f"SCENARIO:\n{prompt}\n\nGENERATED LANGUAGE{self._base_note(run_id)}:\n"
                f"{json_to_mal(outcome.value)}",
                valid_elements=self.valid_elements(run_id, outcome.value),
                source_artifact_id=primary.artifact_id,
            )
            decisions, questions = self.persist_rationale(run_id, drafts, qdrafts)
        return self._result(
            run_id, outcome.passed, outcome.attempts, outcome.diagnostics, decisions, questions
        )

    def _answerable_questions(self, run_id: str) -> list[OpenQuestion]:
        """Open questions a language change may settle: raised in or addressed to stage 1."""
        return [
            q
            for q in self.lco(run_id).open_questions
            if q.status == "open" and StageId.DSL in (q.raised_in_stage, q.target_stage)
        ]

    def _propose_answers(
        self, run_id: str, proposal: RefineProposal, offered: list[OpenQuestion], model: str
    ) -> list[str]:
        """Store the copilot's proposed answers (D-040) for offered questions only; never resolves."""
        ids = {q.question_id for q in offered}
        stored = []
        for answer in proposal.answered_questions:
            text = answer.answer.strip()[: self.settings.caps.resolution]
            if answer.question_id in ids and text and answer.question_id not in stored:
                self.repo.propose_resolution(run_id, answer.question_id, text, model)
                stored.append(answer.question_id)
        return stored

    def apply_change_request(
        self, run_id: str, actor: str = "user", artifact_id: str | None = None
    ) -> StageRunResult:
        """Refine the language with the findings sent back from a later stage (D-040)."""
        artifact = (
            self.lco(run_id).artifact(artifact_id)
            if artifact_id
            else self.latest(run_id, ArtifactKind.CHANGE_REQUEST)
        )
        if artifact is None or artifact.kind != ArtifactKind.CHANGE_REQUEST or artifact.stage != self.stage:
            raise StageFailed("no change request for the language in this run")
        request = ChangeRequest.model_validate_json(self.read(artifact))
        result = self.refine(run_id, request.instruction(), actor)
        return result.model_copy(update={"message": request.summary()})

    def refine(self, run_id: str, instruction: str, actor: str = "user") -> StageRunResult:
        """Change the current language according to ``instruction`` (copilot-proposed change)."""
        self.ensure_started(run_id, actor)
        old = self.current_model(run_id)
        if old is None:
            raise StageFailed("nothing to refine: generate a language first")
        context = assemble(self.lco(run_id), self.blobs, self.stage, "Refine the language.").render()
        offered = self._answerable_questions(run_id)
        prompt = prompts.refine_prompt(
            old.model_dump_json(indent=1),
            instruction,
            context,
            "\n".join(f"{q.question_id} {q.text}" for q in offered),
        )
        proposal, candidate, problem, model_name = None, None, "", ""
        for attempt in (1, 2):
            answer = self.llm.generate_structured(
                system=self.system_prompt(run_id, refine=True),
                prompt=prompt + problem,
                schema=RefineProposal,
                ctx=CallContext(
                    run_id, self.stage, "refine", attempt, self.settings.llm_max_output_tokens_language
                ),
                model=self.settings.main_model(),
            )
            proposal, model_name = answer.value, answer.usage.model
            try:
                candidate = MALModel.model_validate(
                    apply_patch(old.model_dump(mode="json"), proposal.operations)
                )
                break
            except (ValueError, ValidationError) as exc:
                problem = f"\n\nYOUR PATCH WAS REJECTED: {exc}"
        if candidate is None or proposal is None:
            raise StageFailed(f"refinement patch could not be applied{problem}")

        outcome = self._loop(run_id, self.system_prompt(run_id)).run(prompt, initial=candidate)
        decisions: list[DesignDecision] = []
        if outcome.passed and outcome.value is not None:
            affected = changed_elements(old, outcome.value)
            primary = self.latest(run_id, ArtifactKind.MAL_SOURCE)
            drafts = [
                DecisionDraft(
                    stage=self.stage,
                    summary=d.summary,
                    rationale=d.rationale,
                    assumptions=d.assumptions,
                    affected_elements=affected,
                    origin="copilot_proposed",
                    source_artifact_id=primary.artifact_id if primary else None,
                )
                for d in proposal.decisions
            ]
            decisions, _ = self.persist_rationale(run_id, drafts, [])
            self._propose_answers(run_id, proposal, offered, model_name)
        return self._result(run_id, outcome.passed, outcome.attempts, outcome.diagnostics, decisions, [])

    def submit_human_edit(
        self, run_id: str, mal_json: dict | str, rationale: str | None = None, actor: str = "user"
    ) -> StageRunResult:
        """Store a language edited by a human (human-directed decision; no automatic repair)."""
        self.ensure_started(run_id, actor)
        try:
            model = (
                MALModel.model_validate_json(mal_json)
                if isinstance(mal_json, str)
                else MALModel.model_validate(mal_json)
            )
        except ValidationError as exc:
            return self._result(run_id, False, 1, schema_diagnostics(exc), [], [], "edit rejected: schema")
        old = self.current_model(run_id)
        affected = changed_elements(old, model) if old else sorted(model_elements(model))
        result = self._store_version(run_id, model, created_by="human")
        decisions: list[DesignDecision] = []
        if affected:
            drafted, assumptions = False, []
            if not rationale:
                change = f"Changed elements: {', '.join(affected)}\n\nNEW LANGUAGE:\n{json_to_mal(model)}"
                draft = draft_rationale(
                    self.llm, self.settings, run_id=run_id, stage=self.stage, change_description=change
                )
                rationale, assumptions, drafted = draft.rationale, draft.assumptions, True
            primary = self.latest(run_id, ArtifactKind.MAL_SOURCE)
            decisions, _ = self.persist_rationale(
                run_id,
                [
                    DecisionDraft(
                        stage=self.stage,
                        summary=f"Manual edit by {actor} ({len(affected)} elements)"[:200],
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
        model = self.current_model(run_id)
        primary = self.latest(run_id, ArtifactKind.MAL_SOURCE)
        if model is None or primary is None:
            return
        elements = described_elements(model)
        base = self.base_language(run_id)
        if base is not None:  # base asset types with their own description; no LLM call (D-042)
            elements = {**base.glossary_elements(), **elements}
        entries = build_glossary(
            self.llm,
            self.settings,
            run_id=run_id,
            stage=self.stage,
            elements=elements,
            context=json_to_mal(model),
            source_artifact_id=primary.artifact_id,
        )
        self.repo.replace_glossary(run_id, self.stage, entries)

    # ---- legacy contract -----------------------------------------------------------------------

    def legacy_response(self, result: StageRunResult) -> dict:
        """Response of the original ``POST /generate-mal`` endpoint (kept for the old frontend).

        As in the original backend, ``status`` is ``success`` whenever a language was generated -
        also if it does not compile; the compiler verdict is reported in ``compiler_status``.
        """
        model = self.current_model(result.run_id)
        source = self.current_source(result.run_id) or ""
        errors = [d.render() for d in result.diagnostics if d.severity == "error"]
        compiler_status = (
            "Compilation Successful" if result.passed else "Compilation Error:\n" + "\n".join(errors)
        )
        return {
            "status": "success" if model is not None else "error",
            "mal_code": source,
            "compiler_status": compiler_status,
            "parsed_json": json.loads(model.model_dump_json()) if model else None,
            "run_id": result.run_id,
        }
