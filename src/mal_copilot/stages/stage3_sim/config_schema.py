"""Simulation configuration (WP5 M2).

:class:`SimulationConfig` is the primary artifact of stage 3 and the object the human approves at
the stage-3 gate *before* anything is executed. It names the attackers and their entry points,
the targets, the defense states of the baseline, optional TTC overrides, defense *variants* to
compare (common random numbers, D-011), and the Monte Carlo parameters.

:func:`build_config_schema` narrows the static model for the LLM: asset IDs are restricted to the
approved instance model, step and defense names to the approved language. Whether a step exists
*for that particular asset's type* is checked by
:class:`~mal_copilot.validators.sim_config.SimConfigValidator`.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, create_model

from mal_copilot.stages.common.language import LanguageView
from mal_copilot.stages.stage1_dsl.mal_schema import TTCDistribution
from mal_copilot.stages.stage2_instance.models import InstanceSpec


class StepRef(BaseModel):
    asset_id: str
    attack_step: str

    @property
    def key(self) -> str:
        """Qualified instance-step name, e.g. ``inst:db01.exfiltrate``."""
        return f"inst:{self.asset_id}.{self.attack_step}"


class Attacker(BaseModel):
    name: str
    entry_points: list[StepRef]


class DefenseState(BaseModel):
    asset_id: str
    defense: str
    enabled: bool


class TTCOverride(BaseModel):
    """Replace the language's TTC for one step on one asset (``asset_id``) or a whole type."""

    asset_id: str | None = None
    asset_type: str | None = None
    attack_step: str
    distribution: TTCDistribution


class Variant(BaseModel):
    name: str = Field(description="Short identifier, e.g. 'mfa_everywhere'.")
    description: str
    defense_states: list[DefenseState] = Field(description="Changes relative to the baseline.")


class MonteCarlo(BaseModel):
    iterations: int = 1000
    seed: int = 42
    time_horizon: float = Field(default=100.0, description="Compromises later than this count as failed.")


class RationaleNote(BaseModel):
    about: str = Field(description="An asset id, 'asset_id.step', or a variant name.")
    note: str


class SimulationConfig(BaseModel):
    scenario_name: str
    attackers: list[Attacker]
    targets: list[StepRef]
    defense_states: list[DefenseState] = Field(default_factory=list)
    ttc_overrides: list[TTCOverride] = Field(default_factory=list)
    variants: list[Variant] = Field(default_factory=list)
    monte_carlo: MonteCarlo = Field(default_factory=MonteCarlo)
    rationale_notes: list[RationaleNote] = Field(default_factory=list)

    def entry_points(self) -> list[StepRef]:
        return [e for a in self.attackers for e in a.entry_points]

    def variant_names(self) -> list[str]:
        return ["baseline", *[v.name for v in self.variants]]


def _lit(values: list[str]) -> Any:
    return Literal[tuple(values)] if values else str


def build_config_schema(view: LanguageView, spec: InstanceSpec) -> type[BaseModel]:
    """``SimulationConfig`` with enumerations narrowed to the approved language and instance."""
    asset_t = _lit(sorted(a.id for a in spec.assets))
    step_t = _lit(view.all_step_names)
    defense_t = _lit(view.all_defense_names)
    type_t = _lit(view.concrete_types)
    step = create_model("StepRef", asset_id=(asset_t, ...), attack_step=(step_t, ...))
    attacker = create_model("Attacker", name=(str, ...), entry_points=(list[step], ...))
    defense = create_model(
        "DefenseState", asset_id=(asset_t, ...), defense=(defense_t, ...), enabled=(bool, ...)
    )
    override = create_model(
        "TTCOverride",
        asset_id=(asset_t | None, None),
        asset_type=(type_t | None, None),
        attack_step=(step_t, ...),
        distribution=(TTCDistribution, ...),
    )
    variant = create_model(
        "Variant", name=(str, ...), description=(str, ...), defense_states=(list[defense], ...)
    )
    return create_model(
        "SimulationConfigProposal",
        scenario_name=(str, ...),
        attackers=(list[attacker], ...),
        targets=(list[step], ...),
        defense_states=(list[defense], Field(default_factory=list)),
        ttc_overrides=(list[override], Field(default_factory=list)),
        variants=(list[variant], Field(default_factory=list)),
        monte_carlo=(MonteCarlo, Field(default_factory=MonteCarlo)),
        rationale_notes=(list[RationaleNote], Field(default_factory=list)),
    )


def to_config(proposal: BaseModel) -> SimulationConfig:
    return SimulationConfig.model_validate(proposal.model_dump(mode="json"))
