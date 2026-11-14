"""Change requests: findings of a later stage that are sent back to an earlier gate (D-040).

The typical case is stage 2 finding components the approved language cannot represent (gaps):
instead of the supervisor adding the missing assets to the language by hand, the gaps - together
with the component's description and its verbatim quote from the system description - are sent
back to gate 1 and the stage-1 copilot extends the language.

A change request is built deterministically from the stored gap report and validation result of the
later stage; it is stored as a ``change_request`` artifact of the earlier stage (content in blob
storage, the LCO keeps reference + sha256). The instruction for the copilot is rendered from it by
code, so the same request always produces the same prompt.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from mal_copilot.lco.models import StageId


class ChangeItem(BaseModel):
    kind: Literal["gap", "diagnostic"]
    # gap: a component of the system description that has no fitting asset type
    component_id: str | None = None
    name: str | None = None
    description: str | None = None
    source_quote: str | None = None
    reason: str | None = None
    closest_type: str | None = None
    # diagnostic: an error of the later stage's validator
    code: str | None = None
    message: str | None = None
    location: str | None = None

    def render(self) -> str:
        if self.kind == "gap":
            text = f"- Component '{self.name}' ({self.component_id}): {self.description or ''}".rstrip()
            if self.source_quote:
                text += f'\n  Quote from the system description: "{self.source_quote}"'
            text += f"\n  Why it could not be represented: {self.reason}"
            if self.closest_type:
                text += f"\n  Closest existing asset type: {self.closest_type}"
            return text
        location = f" ({self.location})" if self.location else ""
        return f"- Validator error {self.code}{location}: {self.message}"


class ChangeRequest(BaseModel):
    source_run_id: str
    source_stage: StageId
    target_stage: StageId
    source_artifact_id: str | None = None  # the later stage's primary artifact the findings refer to
    source_artifact_version: int | None = None
    items: list[ChangeItem] = Field(default_factory=list)
    note: str | None = None  # the supervisor's own words
    actor: str

    @property
    def gaps(self) -> list[ChangeItem]:
        return [i for i in self.items if i.kind == "gap"]

    @property
    def diagnostics(self) -> list[ChangeItem]:
        return [i for i in self.items if i.kind == "diagnostic"]

    def summary(self) -> str:
        """One line for the gate log."""
        parts = []
        if self.gaps:
            parts.append(
                f"{len(self.gaps)} gap(s): " + ", ".join(i.name or i.component_id or "?" for i in self.gaps)
            )
        if self.diagnostics:
            parts.append(f"{len(self.diagnostics)} validator error(s)")
        if self.note:
            parts.append(f"note: {self.note}")
        return f"Findings of stage {self.source_stage.value} sent back. " + "; ".join(parts)

    def instruction(self) -> str:
        """The refinement instruction for the copilot of the target stage (deterministic)."""
        lines = [
            f"The {self.source_stage.value} stage could not represent parts of the system with the "
            "current language. Extend the language so that each finding below can be modelled.",
        ]
        if self.gaps:
            lines += [
                "",
                "COMPONENTS WITHOUT A FITTING ASSET TYPE:",
                *(i.render() for i in self.gaps),
                "",
                "For every component add a concrete asset type (or extend an existing type if the "
                "component is a variant of it), with the attack steps and defenses the scenario implies "
                "and associations to the existing assets, so it can be linked into the instance model.",
            ]
        if self.diagnostics:
            lines += ["", "ERRORS OF THE LATER STAGE'S VALIDATOR:", *(i.render() for i in self.diagnostics)]
        if self.note:
            lines += ["", f"NOTE OF THE SUPERVISOR: {self.note}"]
        lines += [
            "",
            "Keep every existing asset, attack step, defense and association unless the supervisor's "
            "note asks otherwise: the rest of the system is already mapped onto them.",
        ]
        return "\n".join(lines)
