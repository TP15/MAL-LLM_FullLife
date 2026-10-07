"""Runtime schema derivation: the approved language becomes the type system of stage 2 (WP4 M3).

:func:`build_instance_schema` creates Pydantic models at runtime whose ``Literal`` enumerations
contain exactly the concrete asset types, association fields and defenses of the approved
language. The provider's constrained decoding therefore cannot emit an unknown or abstract type:
*type conformance holds by construction*.

Honesty note (also in ``docs/notes/schema_honesty.md``): what JSON schemas cannot express -
whether a field is valid for *this* asset's type, endpoint type compatibility, multiplicities -
is enforced afterwards by the independent :class:`~mal_copilot.validators.conformance.ConformanceChecker`.

If an enumeration exceeds ``max_enum`` values (provider schema limits), the field falls back to a
plain string; the checker still rejects invalid values. The fallback is reported by
:func:`schema_fallbacks`.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, create_model

from mal_copilot.stages.common.language import LanguageView

MAX_ENUM = 500


def _literal(values: list[str], max_enum: int) -> Any:
    if not values or len(values) > max_enum:
        return str
    return Literal[tuple(values)]


def schema_fallbacks(view: LanguageView, max_enum: int = MAX_ENUM) -> list[str]:
    """Names of the enumerations that fell back to ``str`` for this language."""
    sets = {"type": view.concrete_types, "field": view.all_field_names, "defense": view.all_defense_names}
    return [name for name, values in sets.items() if len(values) > max_enum]


def build_instance_schema(view: LanguageView, max_enum: int = MAX_ENUM) -> type[BaseModel]:
    type_t = _literal(view.concrete_types, max_enum)
    field_t = _literal(view.all_field_names, max_enum)
    defense_t = _literal(view.all_defense_names, max_enum)

    defense = create_model("InstanceDefense", name=(defense_t, ...), enabled=(bool, ...))
    asset = create_model(
        "InstanceAsset",
        id=(str, Field(description="Lower-case slug, unique, e.g. 'web01'.")),
        name=(str, ...),
        type=(type_t, Field(description="Concrete asset type of the language.")),
        source_component=(str, Field(description="component_id of the inventory item.")),
        defenses=(list[defense], Field(default_factory=list)),
    )
    link = create_model(
        "InstanceLink",
        source_id=(str, ...),
        field=(field_t, Field(description="Association field of the source asset's type.")),
        target_id=(str, ...),
    )
    gap = create_model(
        "InstanceGap",
        component=(str, Field(description="component_id that has no fitting asset type.")),
        reason=(str, ...),
        closest_type=(type_t | None, None),
    )
    note = create_model("InstanceMappingNote", asset_id=(str, ...), note=(str, ...))
    return create_model(
        "InstanceProposal",
        assets=(list[asset], ...),
        links=(list[link], ...),
        gaps=(list[gap], Field(default_factory=list)),
        mapping_notes=(list[note], Field(default_factory=list)),
    )
