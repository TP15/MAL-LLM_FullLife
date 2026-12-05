"""Deterministic context assembly (WP2 §9).

Downstream copilots receive upstream knowledge *only* through this module. The assembled context
is organised in tiers:

* **Tier 0** - the validated primary artifacts of all approved upstream stages, verbatim (the
  ground truth a copilot may reference).
* **Tier 1** - curated LCO content: the user intent, stage digests, active design decisions, open
  questions addressed to the target stage, the supervisor's answers to such questions (D-034) and
  the glossary.
* **Task** (tier 9) - the concrete instruction of the current call.

The run's context mode (D-045, evaluation only) selects sections: ``full`` (all of the above),
``artifact_only`` (Tier 0 + task) and ``no_decisions`` (Tier 0, intent, digests, open and answered
questions, glossary + task - only the design decisions are left out). Normal runs are ``full``.

Sections appear in a fixed, stable-first order so that prompt prefixes are cache friendly. The
output is deterministic (all lists sorted, no timestamps), and invalidated decisions never appear.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from mal_copilot.lco.adapters import PRIMARY_KIND, get_adapter
from mal_copilot.lco.ids import matches_any
from mal_copilot.lco.models import ContextMode, DesignDecision, LifecycleContext, OpenQuestion, StageId
from mal_copilot.storage.base import BlobStore


class ContextSection(BaseModel):
    name: str
    tier: Literal[0, 1, 9]
    content: str
    est_tokens: int


class AssembledContext(BaseModel):
    target_stage: StageId
    sections: list[ContextSection]

    def render(self) -> str:
        return "".join(f"=== {s.name} ===\n{s.content}\n" for s in self.sections)

    def total_est_tokens(self) -> int:
        return sum(s.est_tokens for s in self.sections)

    def section(self, name: str) -> ContextSection | None:
        return next((s for s in self.sections if s.name == name), None)


def format_decision(d: DesignDecision) -> str:
    """``D-007 [dsl] summary — rationale (assumptions: …) {elements: Host, Host.compromise}``."""
    text = f"{d.decision_id} [{d.stage.value}] {d.summary} — {d.rationale}"
    if d.assumptions:
        text += f" (assumptions: {'; '.join(d.assumptions)})"
    if d.affected_elements:
        text += " {elements: " + ", ".join(d.affected_elements) + "}"
    return text


def format_answer(q: OpenQuestion) -> str:
    """``Q-002 question? — answer: the supervisor's text``."""
    return f"{q.question_id} {q.text} — answer: {q.resolution}"


def assemble(
    lco: LifecycleContext,
    blobs: BlobStore,
    target_stage: StageId,
    task_text: str,
    focus_elements: set[str] | None = None,
    include_current_stage_decisions: bool = True,
    tokens_per_char: float = 0.25,
    context_mode: ContextMode | None = None,
) -> AssembledContext:
    sections: list[ContextSection] = []
    mode = context_mode or lco.context_mode
    excluded: set[str] = set()
    if mode == "artifact_only":
        excluded = {"user_intent", "digest", "decisions", "open_questions", "answered_questions", "glossary"}
    elif mode == "no_decisions":
        excluded = {"decisions"}

    def add(name: str, tier: Literal[0, 1, 9], content: str) -> None:
        if name.split(":")[0] in excluded:
            return
        if content.strip():
            sections.append(
                ContextSection(
                    name=name, tier=tier, content=content, est_tokens=int(len(content) * tokens_per_char)
                )
            )

    upstream = lco.approved_upstream(target_stage)

    # Tier 0 - the artifacts the digests are based on (sha256 verified on read).
    for stage in upstream:
        digest = lco.current_digest(stage)
        artifact = (
            lco.artifact(digest.based_on_artifact_id)
            if digest
            else lco.latest_artifact(stage, PRIMARY_KIND[stage])
        )
        if artifact is None:
            continue
        data = blobs.get(artifact.blob_uri, artifact.sha256)
        add(f"artifact:{stage.value}", 0, get_adapter(stage).render_tier0(data))

    # Tier 1 - user intent.
    intent = lco.user_intent.text
    if lco.user_intent.attachments:
        intent += "\nAttachments: " + ", ".join(sorted(a.filename for a in lco.user_intent.attachments))
    add("user_intent", 1, intent)

    # Tier 1 - digests of the upstream stages.
    by_id = {q.question_id: q for q in lco.open_questions}
    key_ids: list[str] = []
    for stage in upstream:
        digest = lco.current_digest(stage)
        if digest is None:
            continue
        key_ids += digest.key_decision_ids
        content = digest.intent_summary
        referenced = [by_id[q] for q in sorted(digest.open_question_ids) if q in by_id]
        open_refs = [f"{q.text} ({q.question_id})" for q in referenced if q.status == "open"]
        answered_refs = [format_answer(q) for q in referenced if q.status == "resolved"]
        if open_refs:
            content += " Open: " + " ".join(open_refs)
        if answered_refs:
            content += " Answered: " + " ".join(answered_refs)
        add(f"digest:{stage.value}", 1, content)

    # Tier 1 - active decisions (key decisions first, then by ID).
    decision_stages = list(upstream) + ([target_stage] if include_current_stage_decisions else [])
    decisions = lco.active_decisions(decision_stages)
    if focus_elements is not None:
        decisions = [d for d in decisions if matches_any_element(d.affected_elements, focus_elements)]
    key_set = set(key_ids)
    decisions.sort(key=lambda d: (d.decision_id not in key_set, int(d.decision_id.split("-")[1])))
    add("decisions", 1, "\n".join(format_decision(d) for d in decisions))

    # Tier 1 - open questions addressed to this stage.
    questions = sorted(
        (q for q in lco.open_questions if q.status == "open" and q.target_stage == target_stage),
        key=lambda q: q.question_id,
    )
    add("open_questions", 1, "\n".join(f"{q.question_id} {q.text}" for q in questions))

    # Tier 1 - the supervisor's answers to questions addressed to this stage (D-034).
    answered = sorted(
        (q for q in lco.open_questions if q.status == "resolved" and q.target_stage == target_stage),
        key=lambda q: q.question_id,
    )
    add("answered_questions", 1, "\n".join(format_answer(q) for q in answered))

    # Tier 1 - glossary of upstream stages.
    entries = [g for s in upstream for g in lco.glossary_for(s)]
    if focus_elements is not None:
        entries = [g for g in entries if matches_any(g.element, focus_elements)]
    entries.sort(key=lambda g: (g.stage.order, g.element))
    add("glossary", 1, "\n".join(f"{g.element} ({g.kind}): {g.definition}" for g in entries))

    add("task", 9, task_text)
    return AssembledContext(target_stage=target_stage, sections=sections)


def matches_any_element(elements: list[str], focus: set[str]) -> bool:
    return any(matches_any(e, focus) for e in elements)
