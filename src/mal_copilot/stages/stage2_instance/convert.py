"""Conversion between :class:`InstanceSpec` and the mal-toolbox model format (D-007).

The primary stage-2 artifact is a mal-toolbox model file (JSON), so that attack-graph generation
(stage 3) and external MAL tools work unchanged. Each asset is stored under its numeric toolbox ID
with ``name`` = the instance slug; the copilot's metadata goes into ``extras``. Defense values are
1.0 (enabled) or 0.0 (disabled). The exact layout is documented in
``docs/notes/maltoolbox_format.md``.
"""

from __future__ import annotations

import json
from typing import Any

from mal_copilot.stages.common.language import LanguageView
from mal_copilot.stages.stage2_instance.models import AssetSpec, DefenseSetting, InstanceSpec, LinkSpec
from mal_copilot.validators.maltoolbox_env import maltoolbox_modules


def to_toolbox_model(spec: InstanceSpec, view: LanguageView, name: str = "instance") -> Any:
    """Build a mal-toolbox ``Model`` (raises on structural errors - run the checker first)."""
    model = maltoolbox_modules().Model(name, view.graph)
    by_id = {}
    for index, asset in enumerate(spec.assets):
        by_id[asset.id] = model.add_asset(
            asset_type=asset.type,
            name=asset.id,
            asset_id=index,
            defenses={d.name: 1.0 if d.enabled else 0.0 for d in asset.defenses},
            extras={"display_name": asset.name, "source_component": asset.source_component},
            allow_duplicate_names=False,
        )
    for link in spec.links:
        source, target = by_id[link.source_id], by_id[link.target_id]
        if target not in source.associated_assets.get(link.field, set()):
            source.add_associated_assets(link.field, {target})
    return model


def to_toolbox_json(spec: InstanceSpec, view: LanguageView, name: str = "instance") -> str:
    data = to_toolbox_model(spec, view, name).to_dict()
    return json.dumps(data, indent=2, sort_keys=True)


def from_toolbox_dict(data: dict[str, Any], view: LanguageView) -> InstanceSpec:
    """Read a mal-toolbox model dict back into an :class:`InstanceSpec` (links de-duplicated)."""
    id_to_name = {str(k): v["name"] for k, v in data["assets"].items()}
    assets, links, seen = [], [], set()
    for key in sorted(data["assets"], key=int):
        entry = data["assets"][key]
        extras = entry.get("extras", {})
        assets.append(
            AssetSpec(
                id=entry["name"],
                name=extras.get("display_name", entry["name"]),
                type=entry["type"],
                source_component=extras.get("source_component", ""),
                defenses=[
                    DefenseSetting(name=n, enabled=float(v) >= 0.5)
                    for n, v in sorted(entry.get("defenses", {}).items())
                ],
            )
        )
        for field, targets in sorted(entry.get("associated_assets", {}).items()):
            reverse = view.types[entry["type"]].fields[field].reverse
            for target_key in sorted(targets, key=int):
                target = id_to_name[str(target_key)]
                pair = frozenset({(entry["name"], field), (target, reverse)})
                if pair not in seen:
                    seen.add(pair)
                    links.append(LinkSpec(source_id=entry["name"], field=field, target_id=target))
    return InstanceSpec(assets=assets, links=links)


def attack_graph(spec: InstanceSpec, view: LanguageView) -> Any:
    """Generate the mal-toolbox attack graph of an instance."""
    return maltoolbox_modules().AttackGraph(view.graph, to_toolbox_model(spec, view))
