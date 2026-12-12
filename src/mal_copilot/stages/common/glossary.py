"""Glossary construction (WP3 M6, D-019).

Every element of an approved artifact gets a one-line definition, which later stages see in their
Tier 1 context. Definitions are taken *deterministically* from the artifact wherever it already
carries a description (MAL ``user info``, instance-asset notes). Only elements without a
description are sent to the cheap model in one structured call. The answer is validated strictly:
the returned keys must equal the requested element set exactly (missing or extra keys -> one retry,
then failure).
"""

from __future__ import annotations

from pydantic import BaseModel

from mal_copilot.config import Settings
from mal_copilot.errors import LLMOutputError
from mal_copilot.lco.models import GlossaryEntry, GlossaryKind, StageId
from mal_copilot.llm.base import CallContext, LLMClient


class Definition(BaseModel):
    element: str
    definition: str


class GlossaryOutput(BaseModel):
    definitions: list[Definition]


def _clip(text: str, cap: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= cap else text[: cap - 1].rstrip() + "…"


SYSTEM_PROMPT = (
    "Write a one-sentence definition (max {cap} characters) for EACH listed element of a MAL threat "
    "model. Return exactly the listed element names, no others."
)


def build_glossary(
    llm: LLMClient,
    settings: Settings,
    *,
    run_id: str,
    stage: StageId,
    elements: dict[str, tuple[GlossaryKind, str | None]],
    context: str,
    source_artifact_id: str,
) -> list[GlossaryEntry]:
    """``elements`` maps each qualified name to ``(kind, description or None)``."""
    cap = settings.caps.glossary_def
    definitions = {name: _clip(desc, cap) for name, (_, desc) in elements.items() if desc}
    missing = sorted(name for name in elements if name not in definitions)
    if missing:
        system = SYSTEM_PROMPT.format(cap=cap)
        prompt = f"{context}\n\nELEMENTS TO DEFINE:\n" + "\n".join(missing)
        for attempt in (1, 2):
            out = llm.generate_structured(
                system=system,
                prompt=prompt,
                schema=GlossaryOutput,
                ctx=CallContext(run_id, stage, "glossary", attempt),
                model=settings.cheap_model(),
            )
            returned = {d.element: d.definition for d in out.value.definitions}
            extra, absent = set(returned) - set(missing), set(missing) - set(returned)
            too_long = sorted(n for n, d in returned.items() if len(d) > cap)
            if not extra and not absent and not too_long:
                definitions.update(returned)
                break
            prompt += (
                f"\n\nREJECTED: missing {sorted(absent)}, unexpected {sorted(extra)}, "
                f"too long {too_long}. Return exactly the listed elements."
            )
        else:
            raise LLMOutputError(out.raw_text, "glossary keys do not match the element set")
    return [
        GlossaryEntry(
            stage=stage,
            element=name,
            kind=elements[name][0],
            definition=definitions[name],
            source_artifact_id=source_artifact_id,
        )
        for name in sorted(elements)
    ]
