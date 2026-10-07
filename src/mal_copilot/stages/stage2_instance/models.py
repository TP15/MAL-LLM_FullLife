"""Static data model of stage 2: instance specification, component inventory and gap report.

The LLM answers with a *dynamically* derived schema (:mod:`.dynamic_schema`) whose enumerations
are tied to the approved language. Internally - for validation, storage, human edits and diffs -
the stage uses the static models below, in which types and fields are plain strings.

Links are expressed from the point of view of one asset: ``source_id --field--> target_id``, where
``field`` is an association field of the source asset's type (see
:class:`~mal_copilot.stages.common.language.FieldView`). This is exactly how mal-toolbox stores
associations, and it is unambiguous even if a language reuses an association name.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

SLUG = r"^[a-z0-9][a-z0-9_\-]{0,62}$"


class DefenseSetting(BaseModel):
    name: str
    enabled: bool


class AssetSpec(BaseModel):
    id: str = Field(description="Stable slug, e.g. 'web01'.")
    name: str
    type: str
    source_component: str = Field(description="component_id of the inventory item it represents.")
    defenses: list[DefenseSetting] = Field(default_factory=list)


class LinkSpec(BaseModel):
    source_id: str
    field: str
    target_id: str


class InstanceSpec(BaseModel):
    assets: list[AssetSpec]
    links: list[LinkSpec]

    def asset(self, asset_id: str) -> AssetSpec | None:
        return next((a for a in self.assets if a.id == asset_id), None)


class Component(BaseModel):
    component_id: str = Field(description="Stable slug, e.g. 'c-web-server'.")
    name: str
    description: str
    source_quote: str = Field(description="Verbatim quote (<= 200 characters) from the description.")


class ComponentInventory(BaseModel):
    components: list[Component]


class Gap(BaseModel):
    component: str = Field(description="component_id that cannot be represented.")
    reason: str
    closest_type: str | None = None


class MappingNote(BaseModel):
    asset_id: str
    note: str


class GapReport(BaseModel):
    """Stored as the ``gap_report`` artifact next to the instance model."""

    inventory: list[Component]
    gaps: list[Gap]
    mapping_notes: list[MappingNote] = Field(default_factory=list)

    def to_markdown(self) -> str:
        lines = ["# Gap report", "", "| Component | Reason | Closest type |", "|---|---|---|"]
        names = {c.component_id: c.name for c in self.inventory}
        for g in self.gaps:
            lines.append(f"| {names.get(g.component, g.component)} | {g.reason} | {g.closest_type or '-'} |")
        if not self.gaps:
            lines.append("| - | every component could be represented | - |")
        return "\n".join(lines) + "\n"
