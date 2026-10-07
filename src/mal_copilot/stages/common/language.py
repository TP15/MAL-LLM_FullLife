"""Read-only view of a compiled MAL language (used by all three stages).

:class:`LanguageView` flattens the mal-toolbox ``LanguageGraph`` into plain data that the copilots
and validators need: asset types (with inheritance resolved), the attack steps and defenses of
each type (including inherited ones), and the associations with their field names and
multiplicities. No LLM is involved; the view is derived deterministically from the ``.mal`` source
that passed the stage-1 gate.

Association fields
------------------
For ``Network [networks] * <-- NetworkAccess --> * [hosts] Host`` an asset of type ``Network``
reaches its hosts through the field ``hosts`` and a ``Host`` reaches its networks through the
field ``networks``. :attr:`AssetTypeView.fields` maps every field name usable on a type to a
:class:`FieldView` (target type, association, multiplicity of that end).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from mal_copilot.lco import ids
from mal_copilot.validators.malc import compile_mal
from mal_copilot.validators.maltoolbox_env import maltoolbox_modules


@dataclass(frozen=True)
class StepView:
    name: str
    step_type: str  # "or" | "and" | "defense" | "exist" | "notExist"
    ttc: dict[str, Any] | None
    description: str | None


@dataclass(frozen=True)
class FieldView:
    """One association end as seen from the owning asset type."""

    name: str  # field name used on the owning type
    association: str
    target_type: str
    reverse: str  # field name of the opposite end (used on the target type)
    minimum: int
    maximum: int | None  # None = unbounded


@dataclass
class AssetTypeView:
    name: str
    is_abstract: bool
    parent: str | None
    ancestors: list[str]  # nearest first
    description: str | None
    steps: dict[str, StepView] = field(default_factory=dict)  # attack steps incl. inherited
    defenses: dict[str, StepView] = field(default_factory=dict)  # defenses incl. inherited
    fields: dict[str, FieldView] = field(default_factory=dict)  # association fields incl. inherited

    def is_a(self, type_name: str) -> bool:
        return type_name == self.name or type_name in self.ancestors


@dataclass(frozen=True)
class AssociationView:
    name: str
    left_type: str
    left_field: str
    left_min: int
    left_max: int | None
    right_type: str
    right_field: str
    right_min: int
    right_max: int | None

    @property
    def key(self) -> str:
        """Unique key - association names may repeat with different endpoints in MAL."""
        return f"{self.name}:{self.left_type}.{self.left_field}-{self.right_type}.{self.right_field}"


class LanguageView:
    def __init__(self, lang_spec: dict[str, Any]) -> None:
        self.lang_spec = lang_spec
        self.graph = maltoolbox_modules().LanguageGraph(lang_spec)
        self.language_id: str = lang_spec["defines"].get("id", "")
        self.version: str = lang_spec["defines"].get("version", "")
        self.types: dict[str, AssetTypeView] = {}
        for name, lg_asset in self.graph.assets.items():
            ancestors = [a.name for a in lg_asset.super_assets if a.name != name]
            view = AssetTypeView(
                name=name,
                is_abstract=bool(lg_asset.is_abstract),
                parent=lg_asset.own_super_asset.name if lg_asset.own_super_asset else None,
                ancestors=ancestors,
                description=(lg_asset.info or {}).get("user"),
            )
            for step_name, step in lg_asset.attack_steps.items():
                sv = StepView(step_name, step.type, step.ttc, (step.info or {}).get("user"))
                (view.defenses if step.type == "defense" else view.steps)[step_name] = sv
            for fieldname, assoc in lg_asset.associations.items():
                if assoc.left_field.fieldname == fieldname:
                    end, other = assoc.left_field, assoc.right_field
                else:
                    end, other = assoc.right_field, assoc.left_field
                view.fields[fieldname] = FieldView(
                    name=fieldname,
                    association=assoc.name,
                    target_type=end.asset.name,
                    reverse=other.fieldname,
                    minimum=int(end.minimum or 0),
                    maximum=None if end.maximum is None else int(end.maximum),
                )
            self.types[name] = view
        self.associations: list[AssociationView] = sorted(
            (
                AssociationView(
                    name=a["name"],
                    left_type=a["leftAsset"],
                    left_field=a["leftField"],
                    left_min=int(a["leftMultiplicity"]["min"] or 0),
                    left_max=a["leftMultiplicity"]["max"],
                    right_type=a["rightAsset"],
                    right_field=a["rightField"],
                    right_min=int(a["rightMultiplicity"]["min"] or 0),
                    right_max=a["rightMultiplicity"]["max"],
                )
                for a in lang_spec["associations"]
            ),
            key=lambda a: a.key,
        )

    @classmethod
    def from_source(cls, source: str) -> LanguageView:
        spec, diagnostics = compile_mal(source)
        if spec is None:
            raise ValueError("language does not compile: " + "; ".join(d.message for d in diagnostics))
        return cls(spec)

    # ---- convenience --------------------------------------------------------------------------

    @cached_property
    def concrete_types(self) -> list[str]:
        return sorted(n for n, t in self.types.items() if not t.is_abstract)

    @cached_property
    def association_names(self) -> list[str]:
        return sorted({a.name for a in self.associations})

    @cached_property
    def all_field_names(self) -> list[str]:
        return sorted({f for t in self.types.values() for f in t.fields})

    @cached_property
    def all_step_names(self) -> list[str]:
        return sorted({s for t in self.types.values() for s in t.steps})

    @cached_property
    def all_defense_names(self) -> list[str]:
        return sorted({d for t in self.types.values() for d in t.defenses})

    def is_subtype(self, type_name: str, of: str) -> bool:
        view = self.types.get(type_name)
        return view is not None and view.is_a(of)

    def declaring_type(self, type_name: str, step: str) -> str:
        """The asset type that declares ``step`` (``type_name`` itself or its nearest ancestor)."""
        declared = {a["name"]: {s["name"] for s in a["attackSteps"]} for a in self.lang_spec["assets"]}
        for candidate in [type_name, *self.types[type_name].ancestors]:
            if step in declared.get(candidate, set()):
                return candidate
        return type_name

    def elements(self) -> set[str]:
        """Qualified element names of the language (WP2 §5.3).

        Steps and defenses are attributed to the type that *declares* them, so that a decision
        about ``Machine.connect`` also matches ``Host`` instances through inheritance in stage 3.
        """
        result: set[str] = set()
        for spec_asset in self.lang_spec["assets"]:
            name = spec_asset["name"]
            result.add(ids.asset_type(name))
            for step in spec_asset["attackSteps"]:
                if step["type"] == "defense":
                    result.add(ids.defense(name, step["name"]))
                else:
                    result.add(ids.attack_step(name, step["name"]))
        result.update(ids.association(a.name) for a in self.associations)
        return result

    def summary(self) -> str:
        """Compact, deterministic text description (digest material, prompts)."""
        lines = [f"Language {self.language_id} {self.version}"]
        for name in sorted(self.types):
            t = self.types[name]
            head = f"- {'abstract ' if t.is_abstract else ''}asset {name}"
            if t.parent:
                head += f" extends {t.parent}"
            lines.append(head)
            if t.steps:
                lines.append("    steps: " + ", ".join(f"{s.name}({s.step_type})" for s in t.steps.values()))
            if t.defenses:
                lines.append("    defenses: " + ", ".join(sorted(t.defenses)))
            if t.fields:
                lines.append(
                    "    fields: "
                    + ", ".join(
                        f"{f.name}->{f.target_type}" for f in sorted(t.fields.values(), key=lambda f: f.name)
                    )
                )
        for a in self.associations:
            lines.append(
                f"- association {a.name}: {a.left_type}[{a.left_field}] <-> {a.right_type}[{a.right_field}]"
            )
        return "\n".join(lines)
