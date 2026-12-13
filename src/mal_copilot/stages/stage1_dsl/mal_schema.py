"""Structured intermediate representation of a MAL language (``mal.json``).

MAL-LLM lets the model produce a JSON object that conforms to :class:`MALModel` instead of raw
``.mal`` text: the provider's constrained decoding guarantees the *shape*, Pydantic re-checks it,
and :mod:`~mal_copilot.stages.stage1_dsl.transpile` turns it deterministically into ``.mal`` source
that is then compiled. The schema mirrors the constructs of the MAL grammar that the prototype
supports:

* categories containing assets (optionally abstract, optionally extending another asset),
* attack steps of type OR (``|``), AND (``&``) or defense (``#``), each with an optional
  time-to-compromise (TTC) distribution and a list of *reaches* expressions (``->``, or ``+>`` to
  add to the reaches of an inherited step),
* associations ``Left [leftField] mult <-- Name --> mult [rightField] Right``.

With a base language (D-042) the model holds only the *extension*: new assets (typically extending
base assets), re-declared inherited steps and new associations; the base is appended by the
transpiler. Every element carries a short description, which is emitted as MAL ``user info`` metadata and
feeds the glossary.

Note: when this schema was written the legacy MAL-LLM implementation was not available in this repository;
it was re-implemented from the published description (Pathe & Hacks, ER 2025) - see ADR D-018. The legacy
schema itself is now copied verbatim for the baseline (:mod:`mal_copilot.evaluation.baseline_legacy`, D-044).
"""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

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

#: Words the reference compiler ``malc`` reserves (keywords and the CIA / existence markers).
#: mal-toolbox accepts some of them as identifiers, malc does not - so they are rejected here.
RESERVED_WORDS = frozenset(
    {"C", "I", "A", "E", "let", "include", "abstract", "asset", "category", "associations", "extends", "info"}
)
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# A MAL step expression such as ``access``, ``hosts.connect``, ``host.software[Database].read`` or
# ``(a \/ b).c``. Only characters that cannot break the surrounding syntax are allowed.
_STEP_EXPRESSION = re.compile(r"^[A-Za-z_(][A-Za-z0-9_.\[\]()*\\/\- ]*$")


def _identifier(value: str) -> str:
    if not _IDENTIFIER.match(value):
        raise ValueError(f"{value!r} is not a valid MAL identifier (letters, digits, underscore)")
    if value in RESERVED_WORDS:
        raise ValueError(f"{value!r} is a reserved word of the MAL compiler")
    return value


def _step_expression(value: str) -> str:
    if not _STEP_EXPRESSION.match(value) or "->" in value:
        raise ValueError(f"{value!r} is not a valid MAL step expression (e.g. 'step' or 'field.step')")
    return value


Identifier = Annotated[str, AfterValidator(_identifier)]
StepExpression = Annotated[str, AfterValidator(_step_expression)]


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

    @model_validator(mode="after")
    def _arity(self) -> TTCDistribution:
        expected = TTC_ARITY.get(self.distribution, 0)
        if len(self.parameters) != expected:
            raise ValueError(
                f"{self.distribution} expects {expected} parameter(s), got {len(self.parameters)}"
            )
        return self


class AttackStep(_Strict):
    name: Identifier = Field(description="camelCase identifier, unique within the asset.")
    step_type: Literal["or", "and", "defense"] = Field(
        description="'or': any parent suffices; 'and': all parents needed; 'defense': a countermeasure "
        "that, while enabled, blocks the AND steps it reaches."
    )
    description: str = Field(description="One sentence explaining the step.")
    ttc: TTCDistribution | None = Field(
        default=None, description="Effort to perform the step; for defenses Enabled/Disabled/Bernoulli."
    )
    reaches: list[StepExpression] = Field(
        default_factory=list,
        description="Steps reached next: 'step' on the same asset or 'field.step' via an association "
        "field, e.g. 'hosts.connect'.",
    )
    append_reaches: bool = Field(
        default=False,
        description="true only when the step re-declares a step inherited from the parent asset: its "
        "reaches are added to the inherited ones ('+>') instead of replacing them.",
    )


class Asset(_Strict):
    name: Identifier = Field(description="PascalCase identifier, unique in the language.")
    description: str
    is_abstract: bool = False
    extends: Identifier | None = Field(
        default=None, description="Name of the parent asset (of this language or the base language), if any."
    )
    attack_steps: list[AttackStep]


class Category(_Strict):
    name: Identifier
    description: str
    assets: list[Asset]


class Association(_Strict):
    """``Left [left_field] left_mult <-- name --> right_mult [right_field] Right``.

    ``left_field`` is the name under which *Left* assets are reachable from a *Right* asset, and
    ``right_field`` the name under which *Right* assets are reachable from a *Left* asset.
    """

    name: Identifier = Field(description="PascalCase association name.")
    description: str
    left_asset: Identifier
    left_field: Identifier = Field(
        description="Role of the left asset: the field a RIGHT asset uses to reach it."
    )
    left_multiplicity: Multiplicity
    right_asset: Identifier
    right_field: Identifier = Field(
        description="Role of the right asset: the field a LEFT asset uses to reach it."
    )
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
