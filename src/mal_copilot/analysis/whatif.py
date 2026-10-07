"""What-if analysis: remove associations from the model (WP4b M3).

Typical question: "what if the database server were no longer in the office network?" A cut names an
association from one asset's point of view, ``asset.field=other`` (as mal-toolbox stores it, D-021).

The cut is applied to a *copy* of the model and the attack graph is updated with mal-toolbox's
``partially_regenerate_graph`` - first change the model, then report the removed associations to
the graph (``docs/notes/maltoolbox_api.md`` §3). A test checks that the incremental update gives the
same graph as a full regeneration.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from mal_copilot.validators.maltoolbox_env import maltoolbox_modules


@dataclass(frozen=True, order=True)
class AssociationCut:
    asset: str
    field: str
    other: str

    @classmethod
    def parse(cls, text: str) -> AssociationCut:
        """Parse ``"db-server.networks=office-lan"`` (asset, field, other asset)."""
        left, sep, other = text.partition("=")
        asset, dot, field = left.rpartition(".")
        if not (sep and dot and asset and field and other):
            raise ValueError(f"'{text}' is not of the form ASSET.FIELD=OTHER_ASSET")
        return cls(asset.strip(), field.strip(), other.strip())

    def __str__(self) -> str:
        return f"{self.asset}.{self.field}={self.other}"


def copy_model(model: Any) -> Any:
    """Independent copy of a mal-toolbox model (same language graph)."""
    return maltoolbox_modules().Model._from_dict(model._to_dict(), model.lang_graph)


def apply_cuts(model: Any, cuts: Iterable[AssociationCut]) -> tuple[Any, Any]:
    """Return ``(model copy without the associations, its attack graph)``.

    Raises ``ValueError`` if a cut names an asset or association that does not exist. A link given
    from both sides (``a.f=b`` and ``b.g=a``) is removed once.
    """
    mt = maltoolbox_modules()
    copy = copy_model(model)
    graph = mt.AttackGraph(copy.lang_graph, copy)
    removed = set()
    for cut in sorted(set(cuts)):
        asset, other = copy.get_asset_by_name(cut.asset), copy.get_asset_by_name(cut.other)
        if asset is None or other is None:
            raise ValueError(f"cut {cut}: unknown asset '{cut.asset if asset is None else cut.other}'")
        assoc = asset.lg_asset.associations.get(cut.field)
        reverse = (other, assoc.get_opposite_fieldname(cut.field), asset) if assoc is not None else None
        if reverse in removed:  # the same link was already cut from the other side
            continue
        if other not in asset.associated_assets.get(cut.field, set()):
            raise ValueError(f"cut {cut}: no such association in the model")
        asset.remove_associated_assets(cut.field, {other})
        removed.add((asset, cut.field, other))
    graph.partially_regenerate_graph(removed_associations=removed)
    return copy, graph
