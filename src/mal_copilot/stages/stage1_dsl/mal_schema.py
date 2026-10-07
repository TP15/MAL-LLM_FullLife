"""Structured intermediate representation of a MAL language (``mal.json``).

MAL-LLM lets the model produce a JSON object that conforms to :class:`MALModel` instead of raw
``.mal`` text: the provider's constrained decoding guarantees the *shape*, Pydantic re-checks it,
and :mod:`~mal_copilot.stages.stage1_dsl.transpile` turns it deterministically into ``.mal`` source
that is then compiled. The schema mirrors the constructs of the MAL grammar that the prototype
supports:

* categories containing assets (optionally abstract, optionally extending another asset),
* attack steps of type OR (``|``), AND (``&``) or defense (``#``), each with an optional
  time-to-compromise (TTC) distribution and a list of *reaches* expressions (``->``),
* associations ``Left [leftField] mult <-- Name --> mult [rightField] Right``.

Every element carries a short description, which is emitted as MAL ``user info`` metadata and
feeds the glossary.

Note: the legacy MAL-LLM implementation was not available in this repository; the schema was
re-implemented from the published description (Pathe & Hacks, ER 2025) - see ADR D-018.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TTCName = Literal[
    "Exponential",
    "Gamma",
    "LogNormal",
    "Bernoulli",
    "Uniform",
    "Pareto",
    "TruncatedNormal",
    "Binomial",
    "EasyAndCertain",
    "EasyAndUncertain",
    "HardAndCertain",
    "HardAndUncertain",
    "VeryHardAndCertain",
    "VeryHardAndUncertain",
    "Enabled",
    "Disabled",
    "Zero",
    "Infinity",
]

#: Number of parameters each distribution expects (named shortcuts take none).
TTC_ARITY: dict[str, int] = {
    "Exponential": 1,
    "Bernoulli": 1,
    "Gamma": 2,
    "LogNormal": 2,
    "Uniform": 2,
    "Pareto": 2,
    "TruncatedNormal": 2,
    "Binomial": 2,
}

Multiplicity = Literal["0..1", "1", "1..*", "*"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TTCDistribution(_Strict):
    """Time-to-compromise distribution, e.g. ``Exponential(0.1)`` or ``HardAndUncertain``."""

    distribution: TTCName
    parameters: list[float] = Field(
        default_factory=list,
        description="Parameters of the distribution, e.g. [0.1] for Exponential(0.1); empty for named "
        "distributions such as HardAndCertain.",
    )


class AttackStep(_Strict):
    name: str = Field(description="camelCase identifier, unique within the asset.")
    step_type: Literal["or", "and", "defense"] = Field(
        description="'or': any parent suffices; 'and': all parents needed; 'defense': a countermeasure."
    )
    description: str = Field(description="One sentence explaining the step.")
    ttc: TTCDistribution | None = Field(
        default=None, description="Effort to perform the step; for defenses Enabled/Disabled/Bernoulli."
    )
    reaches: list[str] = Field(
        default_factory=list,
        description="Steps reached next: 'step' on the same asset or 'field.step' via an association "
        "field, e.g. 'hosts.connect'.",
    )


class Asset(_Strict):
    name: str = Field(description="PascalCase identifier, unique in the language.")
    description: str
    is_abstract: bool = False
    extends: str | None = Field(default=None, description="Name of the parent asset, if any.")
    attack_steps: list[AttackStep]


class Category(_Strict):
    name: str
    description: str
    assets: list[Asset]


class Association(_Strict):
    """``Left [left_field] left_mult <-- name --> right_mult [right_field] Right``.

    ``left_field`` is the name under which *Left* assets are reachable from a *Right* asset, and
    ``right_field`` the name under which *Right* assets are reachable from a *Left* asset.
    """

    name: str = Field(description="PascalCase association name.")
    description: str
    left_asset: str
    left_field: str
    left_multiplicity: Multiplicity
    right_asset: str
    right_field: str
    right_multiplicity: Multiplicity


class MALModel(_Strict):
    """A complete MAL language."""

    language_id: str = Field(description="Reverse-DNS identifier, e.g. 'org.mal-lang.reportlang'.")
    version: str = Field(description="Semantic version, e.g. '1.0.0'.")
    categories: list[Category]
    associations: list[Association]

    def assets(self) -> list[Asset]:
        return [a for c in self.categories for a in c.assets]

    def asset(self, name: str) -> Asset | None:
        return next((a for a in self.assets() if a.name == name), None)
