"""Deterministic transpilation ``MALModel`` (JSON) -> ``.mal`` source text.

The output follows the conventional MAL layout::

    #id: "org.mal-lang.examplelang"
    #version: "1.0.0"

    category System
      user info: "..."
    {
      asset Host extends Machine
        user info: "..."
      {
        | connect [Exponential(0.1)]
          user info: "..."
          -> access,
             passwords.obtain
      }
    }

    associations {
      Network [networks] * <-- NetworkAccess --> * [hosts] Host
        user info: "..."
    }

The function is pure: the same model always produces the same bytes, which is what makes the
sha256-based provenance in the LCO meaningful.
"""

from __future__ import annotations

from mal_copilot.stages.stage1_dsl.mal_schema import (
    Asset,
    Association,
    AttackStep,
    MALModel,
    TTCDistribution,
)

_OPERATOR = {"or": "|", "and": "&", "defense": "#"}


def _info(text: str) -> str:
    """Escape a description for a MAL ``user info`` string literal."""
    cleaned = " ".join(text.replace('"', "'").replace("\\", "/").split())
    return f'user info: "{cleaned}"'


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def render_ttc(ttc: TTCDistribution) -> str:
    if not ttc.parameters:
        return ttc.distribution
    return f"{ttc.distribution}({', '.join(_number(p) for p in ttc.parameters)})"


def _render_step(step: AttackStep, indent: str) -> list[str]:
    head = f"{indent}{_OPERATOR[step.step_type]} {step.name}"
    if step.ttc is not None:
        head += f" [{render_ttc(step.ttc)}]"
    lines = [head]
    if step.description:
        lines.append(f"{indent}  {_info(step.description)}")
    if step.reaches:
        lines.append(f"{indent}  -> {step.reaches[0]}" + ("," if len(step.reaches) > 1 else ""))
        for i, target in enumerate(step.reaches[1:], start=1):
            comma = "," if i < len(step.reaches) - 1 else ""
            lines.append(f"{indent}     {target}{comma}")
    return lines


def _render_asset(asset: Asset, indent: str) -> list[str]:
    head = f"{indent}{'abstract ' if asset.is_abstract else ''}asset {asset.name}"
    if asset.extends:
        head += f" extends {asset.extends}"
    lines = [head]
    if asset.description:
        lines.append(f"{indent}  {_info(asset.description)}")
    lines.append(f"{indent}{{")
    for step in asset.attack_steps:
        lines += _render_step(step, indent + "  ")
    lines.append(f"{indent}}}")
    return lines


def _render_association(assoc: Association, indent: str) -> list[str]:
    line = (
        f"{indent}{assoc.left_asset} [{assoc.left_field}] {assoc.left_multiplicity} "
        f"<-- {assoc.name} --> {assoc.right_multiplicity} [{assoc.right_field}] {assoc.right_asset}"
    )
    lines = [line]
    if assoc.description:
        lines.append(f"{indent}  {_info(assoc.description)}")
    return lines


def json_to_mal(model: MALModel) -> str:
    """Render ``model`` as ``.mal`` source text."""
    lines = [f'#id: "{model.language_id}"', f'#version: "{model.version}"', ""]
    for category in model.categories:
        lines.append(f"category {category.name}")
        if category.description:
            lines.append(f"  {_info(category.description)}")
        lines.append("{")
        for i, asset in enumerate(category.assets):
            if i:
                lines.append("")
            lines += _render_asset(asset, "  ")
        lines += ["}", ""]
    lines.append("associations {")
    for assoc in model.associations:
        lines += _render_association(assoc, "  ")
    lines.append("}")
    return "\n".join(lines) + "\n"
