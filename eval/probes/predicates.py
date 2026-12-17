"""Probe predicates (FR-20): deterministic functions over downstream artefacts.

Each predicate gets the :class:`ProbeInput` of one run and the probe's ``params`` and returns ``True`` (the
probe holds), ``False`` (it does not hold) or ``None`` (not applicable, e.g. the artefact does not exist).
No LLM is involved. Loaded by ``mal_copilot.evaluation.probes`` from this file.
"""

from __future__ import annotations

from typing import Any


def _assets(inp: Any) -> list[dict[str, Any]]:
    model = inp.instance_model
    return list((model or {}).get("assets", {}).values())


def _names(params: dict[str, Any], key: str) -> set[str]:
    """``params[key]`` or the alternatives ``params[key + "_any"]`` (names differ between languages)."""
    values = params.get(f"{key}_any") or []
    if key in params:
        values = [params[key], *values]
    return {str(v) for v in values}


def _type_of(inp: Any) -> dict[str, str]:
    return {a["name"]: a["type"] for a in _assets(inp)}


def _types(inp: Any, asset_types: set[str]) -> set[str]:
    """Asset types in ``asset_types`` or extending one of them (from the stage-1 language)."""
    out = set(asset_types)
    for t in asset_types:
        out |= set(inp.subtypes.get(t, ()))
    return out


def link_field_used(inp: Any, params: dict[str, Any]) -> bool | None:
    if inp.instance_model is None:
        return None
    fields = _names(params, "field")
    return any(a.get("associated_assets", {}).get(f) for a in _assets(inp) for f in fields)


def link_field_unused(inp: Any, params: dict[str, Any]) -> bool | None:
    """No asset uses any of the given association fields (counter-conventions of B-OVR, D-079)."""
    used = link_field_used(inp, params)
    return None if used is None else not used


def no_asset_of_type(inp: Any, params: dict[str, Any]) -> bool | None:
    if inp.instance_model is None:
        return None
    return all(a["type"] not in _names(params, "type") for a in _assets(inp))


def every_asset_linked(inp: Any, params: dict[str, Any]) -> bool | None:
    if inp.instance_model is None:
        return None
    selected = [a for a in _assets(inp) if a["type"] in _types(inp, _names(params, "type"))]
    if not selected:
        return False
    exactly = params.get("exactly")
    for a in selected:
        n = sum(len(a.get("associated_assets", {}).get(f, {})) for f in _names(params, "field"))
        if n == 0 or (exactly is not None and n != exactly):
            return False
    return True


def target_step(inp: Any, params: dict[str, Any]) -> bool | None:
    if inp.sim_config is None:
        return None
    types = _type_of(inp)
    wanted = _types(inp, _names(params, "asset_type")) if _names(params, "asset_type") else None
    return any(
        t["attack_step"] in _names(params, "step") and (wanted is None or types.get(t["asset_id"]) in wanted)
        for t in inp.sim_config.get("targets", [])
    )


def entry_point_step(inp: Any, params: dict[str, Any]) -> bool | None:
    if inp.sim_config is None:
        return None
    types = _type_of(inp)
    wanted = _types(inp, _names(params, "asset_type")) if _names(params, "asset_type") else None
    return any(
        e["attack_step"] in _names(params, "step") and (wanted is None or types.get(e["asset_id"]) in wanted)
        for att in inp.sim_config.get("attackers", [])
        for e in att.get("entry_points", [])
    )


def variant_enables(inp: Any, params: dict[str, Any]) -> bool | None:
    if inp.sim_config is None:
        return None
    types = _type_of(inp)
    wanted = _types(inp, _names(params, "asset_type")) if _names(params, "asset_type") else None
    return any(
        d["defense"] in _names(params, "defense")
        and d.get("enabled", True)
        and (wanted is None or types.get(d["asset_id"]) in wanted)
        for v in inp.sim_config.get("variants", [])
        for d in v.get("defense_states", [])
    )


def report_cites_upstream(inp: Any, params: dict[str, Any]) -> bool | None:
    if inp.report is None or inp.upstream_id is None:
        return None
    return inp.upstream_id in inp.report_citations


def gap_reported(inp: Any, params: dict[str, Any]) -> bool | None:
    if inp.gap_report is None:
        return None
    return any(g.get("component") in _names(params, "component") for g in inp.gap_report.get("gaps", []))


PREDICATES = {
    f.__name__: f
    for f in (
        link_field_used,
        link_field_unused,
        no_asset_of_type,
        every_asset_linked,
        target_step,
        entry_point_step,
        variant_enables,
        report_cites_upstream,
        gap_reported,
    )
}
