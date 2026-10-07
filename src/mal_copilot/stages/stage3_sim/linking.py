"""Linking simulation findings back to design decisions (WP5 M6). Pure code, no LLM.

For each frequent attack path, the qualified elements it touches are collected:

* every step:          ``inst:<asset>.<step>``, the instance asset ``inst:<asset>``,
  the declaring language step ``<Type>.<step>`` and the concrete asset type ``<Type>``;
* every association crossed between two consecutive steps on different assets: ``assoc:<Name>``.

A design decision is *linked* to the path if one of its ``affected_elements`` matches one of these
elements under the prefix rule of :func:`~mal_copilot.lco.ids.matches`. Only active decisions are
considered, so an overridden decision can never be cited as an explanation.
"""

from __future__ import annotations

from typing import Any

from mal_copilot.lco import ids
from mal_copilot.lco.models import LifecycleContext
from mal_copilot.stages.common.language import LanguageView
from mal_copilot.stages.stage2_instance.models import InstanceSpec


def _split(key: str) -> tuple[str, str]:
    asset, step = key.removeprefix("inst:").rsplit(".", 1)
    return asset, step


def path_elements(path: list[str], view: LanguageView, spec: InstanceSpec) -> set[str]:
    types = {a.id: a.type for a in spec.assets}
    fields: dict[frozenset[str], set[str]] = {}
    for link in spec.links:
        source_type = view.types[types[link.source_id]]
        fields.setdefault(frozenset({link.source_id, link.target_id}), set()).add(
            source_type.fields[link.field].association
        )
    elements: set[str] = set()
    previous: str | None = None
    for key in path:
        asset, step = _split(key)
        type_name = types[asset]
        elements |= {
            key,
            ids.instance_asset(asset),
            ids.asset_type(type_name),
            ids.attack_step(view.declaring_type(type_name, step), step),
        }
        if previous is not None and previous != asset:
            elements |= {ids.association(a) for a in fields.get(frozenset({previous, asset}), set())}
        previous = asset
    return elements


def linked_decisions(lco: LifecycleContext, elements: set[str]) -> list[str]:
    return [
        d.decision_id
        for d in lco.active_decisions()
        if any(ids.matches(e, x) for e in d.affected_elements for x in elements)
    ]


def link_findings(
    lco: LifecycleContext, metrics: dict[str, Any], view: LanguageView, spec: InstanceSpec
) -> dict[str, Any]:
    """``{target: {"paths": [{"path", "variant", "frequency", "decisions"}], "decisions": [...]}}``."""
    findings: dict[str, Any] = {}
    for variant, per_target in metrics["variants"].items():
        for target, stats in per_target.items():
            entry = findings.setdefault(target, {"paths": [], "decisions": set()})
            for top in stats["top_paths"]:
                decisions = linked_decisions(lco, path_elements(top["path"], view, spec))
                entry["paths"].append(
                    {
                        "variant": variant,
                        "path": top["path"],
                        "frequency": top["frequency"],
                        "decisions": decisions,
                    }
                )
                entry["decisions"].update(decisions)
    for entry in findings.values():
        entry["decisions"] = sorted(entry["decisions"], key=lambda d: int(d.split("-")[1]))
    return findings
