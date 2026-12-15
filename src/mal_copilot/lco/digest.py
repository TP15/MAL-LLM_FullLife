"""Stage digests (WP2 §11).

When a stage is approved, a cheap model writes a :class:`~mal_copilot.lco.models.StageDigest`: a
short intent summary plus references to the key decisions, open questions and glossary elements
of the stage. The LLM only *selects* and *summarises*; every reference is validated
deterministically against the LCO (exists, belongs to the stage, is active/open). Provenance fields
(``based_on_artifact_*``, ``generated_by_model``) are filled in by code. On a violation the writer
retries once with the diagnostics appended, then raises - it never silently truncates or drops
references.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from mal_copilot.config import Settings
from mal_copilot.errors import LLMOutputError
from mal_copilot.lco.adapters import PRIMARY_KIND, get_adapter
from mal_copilot.lco.caps import check_caps
from mal_copilot.lco.models import (
    Diagnostic,
    DigestDraft,
    LifecycleContext,
    Severity,
    StageId,
)
from mal_copilot.llm.base import CallContext, LLMClient
from mal_copilot.storage.base import BlobStore

SYSTEM_PROMPT = """You write the hand-over digest of an approved stage in a MAL (Meta Attack Language)
threat-modelling pipeline. The digest is read by the copilot of the next stage.
Rules:
- intent_summary: what the approved artifact captures and why, in plain prose (max {cap} characters).
- key_decision_ids / open_question_ids / glossary_elements: choose ONLY from the IDs listed in the
  input. Never invent IDs. Pick the decisions the next stage most needs to know.
"""


class DigestOutput(BaseModel):
    intent_summary: str = Field(description="Plain-prose summary of the approved artifact.")
    key_decision_ids: list[str] = Field(description="IDs such as D-001, chosen from the input.")
    open_question_ids: list[str] = Field(description="IDs such as Q-001, chosen from the input.")
    glossary_elements: list[str] = Field(description="Element names chosen from the input glossary.")


def _diag(code: str, message: str) -> Diagnostic:
    return Diagnostic(severity=Severity.ERROR, code=code, message=message)


class DigestWriter:
    def __init__(self, llm: LLMClient, settings: Settings) -> None:
        self.llm = llm
        self.settings = settings

    def _material(self, lco: LifecycleContext, blobs: BlobStore, stage: StageId) -> tuple[str, str, str]:
        artifact = lco.latest_artifact(stage, PRIMARY_KIND[stage])
        assert artifact is not None, "approve() guarantees a primary artifact"
        data = blobs.get(artifact.blob_uri, artifact.sha256)
        decisions = (
            "\n".join(f"{d.decision_id}: {d.summary}" for d in lco.active_decisions([stage])) or "(none)"
        )
        # Answered questions are handed on with the supervisor's answer (D-034).
        questions = (
            "\n".join(
                f"{q.question_id}: {q.text}"
                + (f" (answered: {q.resolution})" if q.status == "resolved" else "")
                for q in lco.open_questions
                if q.raised_in_stage == stage and q.status not in ("superseded", "dismissed")  # D-039, D-078
            )
            or "(none)"
        )
        glossary = ", ".join(g.element for g in lco.glossary_for(stage)) or "(none)"
        prompt = (
            f"USER INTENT:\n{lco.user_intent.text}\n\n"
            f"APPROVED ARTIFACT ({stage.value}):\n{get_adapter(stage).digest_material(lco, data)}\n\n"
            f"ACTIVE DECISIONS:\n{decisions}\n\nOPEN QUESTIONS:\n{questions}\n\n"
            f"GLOSSARY ELEMENTS:\n{glossary}\n"
        )
        return prompt, artifact.artifact_id, artifact.sha256

    def validate(self, lco: LifecycleContext, stage: StageId, draft: DigestDraft) -> list[Diagnostic]:
        """Deterministic checks of the references chosen by the LLM."""
        found = check_caps(draft, self.settings.caps)
        for decision_id in draft.key_decision_ids:
            decision = lco.decision(decision_id)
            if decision is None:
                found.append(_diag("DIGEST_UNKNOWN_DECISION", f"{decision_id} does not exist"))
            elif decision.stage != stage:
                found.append(_diag("DIGEST_DECISION_OTHER_STAGE", f"{decision_id} is from {decision.stage}"))
            elif decision.status != "active":
                found.append(_diag("DIGEST_DECISION_INVALIDATED", f"{decision_id} is {decision.status}"))
        questions = {q.question_id: q for q in lco.open_questions}
        for question_id in draft.open_question_ids:
            if question_id not in questions:
                found.append(_diag("DIGEST_UNKNOWN_QUESTION", f"{question_id} does not exist"))
            elif questions[question_id].status == "superseded":
                found.append(_diag("DIGEST_QUESTION_SUPERSEDED", f"{question_id} was superseded"))
            elif questions[question_id].status == "dismissed":
                found.append(_diag("DIGEST_QUESTION_DISMISSED", f"{question_id} is not relevant (D-078)"))
        glossary = {g.element for g in lco.glossary_for(stage)}
        for element in draft.glossary_elements:
            if element not in glossary:
                found.append(_diag("DIGEST_UNKNOWN_ELEMENT", f"{element} is not in the glossary"))
        return found

    def write(self, lco: LifecycleContext, blobs: BlobStore, stage: StageId) -> DigestDraft:
        prompt, artifact_id, sha = self._material(lco, blobs, stage)
        system = SYSTEM_PROMPT.format(cap=self.settings.caps.intent_summary)
        model = self.settings.cheap_model()
        diagnostics: list[Diagnostic] = []
        for attempt in (1, 2):
            full_prompt = prompt
            if diagnostics:
                full_prompt += "\nYOUR PREVIOUS ANSWER WAS REJECTED:\n" + "\n".join(
                    d.render() for d in diagnostics
                )
            result = self.llm.generate_structured(
                system=system,
                prompt=full_prompt,
                schema=DigestOutput,
                ctx=CallContext(lco.run_id, stage, "digest", attempt),
                model=model,
            )
            out = result.value
            draft = DigestDraft(
                stage=stage,
                intent_summary=out.intent_summary,
                key_decision_ids=sorted(set(out.key_decision_ids)),
                open_question_ids=sorted(set(out.open_question_ids)),
                glossary_elements=sorted(set(out.glossary_elements)),
                based_on_artifact_id=artifact_id,
                based_on_artifact_sha256=sha,
                generated_by_model=result.usage.model,
            )
            diagnostics = self.validate(lco, stage, draft)
            if not diagnostics:
                return draft
        raise LLMOutputError(result.raw_text, [d.model_dump(mode="json") for d in diagnostics])
