"""Write-time cap checks (WP2 §5.4, D-003, D-013).

Caps are *configurable* length limits for the textual fields of the LCO. They are deliberately not
part of the Pydantic schemas: the schemas must keep loading historic runs after a cap has been
changed. Instead, the repository calls :func:`check_caps` before every write and raises
:class:`~mal_copilot.errors.CapExceeded`. LLM-facing callers call it *before* writing, so that they
can feed the diagnostics back to the model and retry instead of failing.
"""

from __future__ import annotations

from pydantic import BaseModel

from mal_copilot.config import Caps
from mal_copilot.lco.models import (
    DecisionDraft,
    Diagnostic,
    DigestDraft,
    GateEventDraft,
    GlossaryEntry,
    QuestionDraft,
    Severity,
)


def _too_long(field: str, value: str | None, limit: int) -> Diagnostic | None:
    if value is not None and len(value) > limit:
        return Diagnostic(
            severity=Severity.ERROR,
            code="CAP_EXCEEDED",
            message=f"{field} has {len(value)} characters, the cap is {limit}",
            location=field,
        )
    return None


def check_caps(obj: BaseModel, caps: Caps) -> list[Diagnostic]:
    """Return one diagnostic per violated cap (empty list = within all caps)."""
    found: list[Diagnostic | None] = []
    if isinstance(obj, DecisionDraft):
        found += [
            _too_long("summary", obj.summary, caps.summary),
            _too_long("rationale", obj.rationale, caps.rationale),
        ]
        found += [_too_long(f"assumptions[{i}]", a, caps.assumption) for i, a in enumerate(obj.assumptions)]
        if len(obj.assumptions) > caps.assumptions_count:
            found.append(
                Diagnostic(
                    severity=Severity.ERROR,
                    code="CAP_EXCEEDED",
                    message=f"{len(obj.assumptions)} assumptions, the cap is {caps.assumptions_count}",
                    location="assumptions",
                )
            )
    elif isinstance(obj, QuestionDraft):
        found.append(_too_long("text", obj.text, caps.question))
    elif isinstance(obj, GlossaryEntry):
        found.append(_too_long(f"definition[{obj.element}]", obj.definition, caps.glossary_def))
    elif isinstance(obj, DigestDraft):
        found.append(_too_long("intent_summary", obj.intent_summary, caps.intent_summary))
    elif isinstance(obj, GateEventDraft):
        found.append(_too_long("comment", obj.comment, caps.comment))
    return [d for d in found if d is not None]


def check_resolution(resolution: str, caps: Caps) -> list[Diagnostic]:
    """Cap of a supervisor's answer to an open question (D-034)."""
    found = _too_long("resolution", resolution, caps.resolution)
    return [found] if found else []


def check_image_description(text: str, caps: Caps) -> list[Diagnostic]:
    """Cap of the text that stands for an uploaded image (D-037)."""
    found = _too_long("image_description", text, caps.image_description)
    return [found] if found else []
