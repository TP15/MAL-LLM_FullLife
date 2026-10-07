"""Qualified element names of a :class:`MALModel` and element diffs between versions.

The names follow WP2 §5.3 and are identical to those derived from the compiled language by
:meth:`~mal_copilot.stages.common.language.LanguageView.elements` (steps belong to the asset that
declares them). They are used to compute ``affected_elements`` of design decisions in code.
"""

from __future__ import annotations

from mal_copilot.lco import ids
from mal_copilot.lco.models import GlossaryKind
from mal_copilot.stages.stage1_dsl.mal_schema import MALModel


def model_elements(model: MALModel) -> set[str]:
    return set(described_elements(model))


def described_elements(model: MALModel) -> dict[str, tuple[GlossaryKind, str | None]]:
    """Every element with its glossary kind and the description the model carries for it."""
    result: dict[str, tuple[GlossaryKind, str | None]] = {}
    for asset in model.assets():
        result[ids.asset_type(asset.name)] = ("asset_type", asset.description or None)
        for step in asset.attack_steps:
            if step.step_type == "defense":
                result[ids.defense(asset.name, step.name)] = ("defense", step.description or None)
            else:
                result[ids.attack_step(asset.name, step.name)] = ("attack_step", step.description or None)
    for assoc in model.associations:
        name = ids.association(assoc.name)
        previous = result.get(name)
        result[name] = ("association", (previous[1] if previous else None) or assoc.description or None)
    return result


def changed_elements(old: MALModel, new: MALModel) -> list[str]:
    """Elements that were added, removed or whose definition changed between two versions."""
    old_defs, new_defs = _definitions(old), _definitions(new)
    names = set(old_defs) | set(new_defs)
    return sorted(n for n in names if old_defs.get(n) != new_defs.get(n))


def _definitions(model: MALModel) -> dict[str, str]:
    """Canonical JSON per element, used to detect modifications (not only additions/removals)."""
    defs: dict[str, str] = {}
    for asset in model.assets():
        header = asset.model_dump_json(exclude={"attack_steps", "description"})
        defs[ids.asset_type(asset.name)] = header
        for step in asset.attack_steps:
            key = (
                ids.defense(asset.name, step.name)
                if step.step_type == "defense"
                else ids.attack_step(asset.name, step.name)
            )
            defs[key] = step.model_dump_json(exclude={"description"})
    for assoc in sorted(model.associations, key=lambda a: a.model_dump_json()):
        key = ids.association(assoc.name)
        defs[key] = defs.get(key, "") + assoc.model_dump_json(exclude={"description"})
    return defs
