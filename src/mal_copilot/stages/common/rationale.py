"""Rationale capture: design decisions and open questions (D-009), shared by all stages.

After an artifact passed validation, a *separate*, cheaper LLM call extracts the design decisions
behind it (summary, rationale, assumptions) and open questions for later stages. Keeping this out
of the generation prompt leaves the proven generation prompt untouched and the extraction cheap.

The LLM may *name* the elements a decision is about, but those names are only accepted if they
exist in the artifact (``valid_elements``). For refinements and human edits the affected elements
are computed purely in code from the element diff between two artifact versions
(:func:`element_diff`); the LLM is never the source of ``affected_elements`` there.
"""

from __future__ import annotations

import logging
from typing import Literal

from pydantic import BaseModel, Field

from mal_copilot.config import Settings
from mal_copilot.errors import LLMOutputError
from mal_copilot.lco.caps import check_caps
from mal_copilot.lco.models import DecisionDraft, Diagnostic, QuestionDraft, Severity, StageId
from mal_copilot.llm.base import CallContext, LLMClient

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You document the design rationale of an artifact in a MAL (Meta Attack Language)
threat-modelling pipeline. Extract the NON-TRIVIAL design decisions a reviewer should know about
(abstractions chosen, things deliberately left out, modelling assumptions, value choices such as
time-to-compromise distributions) and open questions that a LATER stage must resolve.
Rules:
- summary <= {summary} characters, rationale <= {rationale} characters, each assumption <= {assumption}
  characters, at most {count} assumptions per decision, question text <= {question} characters.
- elements: name ONLY elements from the provided ELEMENTS list, using exactly the given spelling.
- target_stage of a question: one of {targets}.
- Prefer 3-8 decisions. Do not restate the artifact; explain WHY.
"""


class ProposedDecision(BaseModel):
    summary: str
    rationale: str
    assumptions: list[str] = Field(default_factory=list)
    elements: list[str] = Field(description="Qualified element names from the ELEMENTS list.")


class ProposedQuestion(BaseModel):
    text: str
    target_stage: Literal["dsl", "instance", "simulation"]


class RationaleOutput(BaseModel):
    decisions: list[ProposedDecision]
    open_questions: list[ProposedQuestion] = Field(default_factory=list)


class DraftedRationale(BaseModel):
    rationale: str
    assumptions: list[str] = Field(default_factory=list)


def element_diff(old: set[str], new: set[str]) -> list[str]:
    """Elements added or removed between two artifact versions (sorted)."""
    return sorted(old.symmetric_difference(new))


def _diagnostics(
    out: RationaleOutput, stage: StageId, valid: set[str], settings: Settings
) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    for i, d in enumerate(out.decisions):
        unknown = sorted(set(d.elements) - valid)
        if unknown:
            found.append(
                Diagnostic(
                    severity=Severity.ERROR,
                    code="RATIONALE_UNKNOWN_ELEMENT",
                    message=f"decision {i}: elements not in the artifact: {', '.join(unknown)}",
                )
            )
        draft = DecisionDraft(
            stage=stage,
            summary=d.summary,
            rationale=d.rationale,
            assumptions=d.assumptions,
            affected_elements=[],
            origin="copilot_proposed",
        )
        found += [
            x.model_copy(update={"message": f"decision {i}: {x.message}"})
            for x in check_caps(draft, settings.caps)
        ]
    for i, q in enumerate(out.open_questions):
        if StageId(q.target_stage).order < stage.order:
            found.append(
                Diagnostic(
                    severity=Severity.ERROR,
                    code="RATIONALE_PAST_STAGE",
                    message=f"question {i} targets an earlier stage",
                )
            )
        draft_q = QuestionDraft(raised_in_stage=stage, target_stage=stage, text=q.text)
        found += [
            x.model_copy(update={"message": f"question {i}: {x.message}"})
            for x in check_caps(draft_q, settings.caps)
        ]
    return found


def extract_rationale(
    llm: LLMClient,
    settings: Settings,
    *,
    run_id: str,
    stage: StageId,
    material: str,
    valid_elements: set[str],
    source_artifact_id: str,
) -> tuple[list[DecisionDraft], list[QuestionDraft]]:
    """Cheap structured call -> validated decision and question drafts (one retry on violations).

    If the second answer still violates the rules, the offending decisions/questions are dropped
    and a warning is logged; the stage itself does not fail because of missing documentation.
    """
    targets = ", ".join(s.value for s in StageId if s.order >= stage.order)
    system = SYSTEM_PROMPT.format(
        summary=settings.caps.summary,
        rationale=settings.caps.rationale,
        assumption=settings.caps.assumption,
        count=settings.caps.assumptions_count,
        question=settings.caps.question,
        targets=targets,
    )
    prompt = f"{material}\n\nELEMENTS:\n" + "\n".join(sorted(valid_elements))
    out: RationaleOutput | None = None
    for attempt in (1, 2):
        try:
            out = llm.generate_structured(
                system=system,
                prompt=prompt,
                schema=RationaleOutput,
                ctx=CallContext(run_id, stage, "rationale", attempt),
                model=settings.cheap_model(),
            ).value
        except LLMOutputError as exc:
            log.warning("rationale extraction failed: %s", exc)
            continue
        problems = _diagnostics(out, stage, valid_elements, settings)
        if not problems:
            break
        prompt += "\n\nYOUR PREVIOUS ANSWER WAS REJECTED:\n" + "\n".join(p.render() for p in problems)
    if out is None:
        return [], []

    decisions: list[DecisionDraft] = []
    for d in out.decisions:
        draft = DecisionDraft(
            stage=stage,
            summary=d.summary,
            rationale=d.rationale,
            assumptions=d.assumptions,
            affected_elements=sorted(set(d.elements) & valid_elements),
            origin="copilot_proposed",
            source_artifact_id=source_artifact_id,
        )
        if check_caps(draft, settings.caps):
            log.warning("dropping decision exceeding caps: %s", d.summary[:60])
            continue
        decisions.append(draft)
    questions = []
    for q in out.open_questions:
        target = StageId(q.target_stage)
        if target.order < stage.order:
            continue
        qd = QuestionDraft(raised_in_stage=stage, target_stage=target, text=q.text)
        if not check_caps(qd, settings.caps):
            questions.append(qd)
    return decisions, questions


DRAFT_SYSTEM_PROMPT = (
    "A human expert changed an artifact of a MAL threat-modelling pipeline without explaining "
    "why. Draft a neutral, plausible rationale (<= {cap} characters) and the "
    "assumptions it relies on. Mark uncertainty explicitly."
)


def draft_rationale(
    llm: LLMClient, settings: Settings, *, run_id: str, stage: StageId, change_description: str
) -> DraftedRationale:
    """Draft a rationale for a human edit that came without one (``rationale_drafted_by_llm``)."""
    system = DRAFT_SYSTEM_PROMPT.format(cap=settings.caps.rationale)
    return llm.generate_structured(
        system=system,
        prompt=change_description,
        schema=DraftedRationale,
        ctx=CallContext(run_id, stage, "rationale_draft"),
        model=settings.cheap_model(),
    ).value
