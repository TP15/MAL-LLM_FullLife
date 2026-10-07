"""Stage-3 validator: a simulation configuration must reference the approved artifacts (WP5 M3).

Error codes:

=========================== ===========================================================
``SIM_NO_ATTACKER``          no attacker with at least one entry point
``SIM_NO_TARGET``            no target
``SIM_UNKNOWN_ASSET``        asset id not in the approved instance model
``SIM_UNKNOWN_STEP``         attack step not defined for that asset's type (incl. inherited)
``SIM_UNKNOWN_DEFENSE``      defense not defined for that asset's type
``SIM_UNKNOWN_TYPE``         TTC override for a type that is not in the language
``SIM_OVERRIDE_TARGET``      TTC override names neither or both of asset_id / asset_type
``SIM_INVALID_DISTRIBUTION`` distribution parameters invalid (arity or range)
``SIM_ITERATIONS_BOUNDS``    iterations outside ``1..MALC_SIM_MAX_ITERATIONS``
``SIM_HORIZON_BOUNDS``       time horizon outside ``(0, MALC_SIM_MAX_HORIZON]``
``SIM_DUPLICATE_VARIANT``    two variants share a name (or a variant is called "baseline")
=========================== ===========================================================

Warnings: ``SIM_TARGET_UNREACHABLE`` (target not reachable from the entry points in the attack
graph even ignoring TTCs and defenses), ``SIM_ENTRY_IS_TARGET``.
"""

from __future__ import annotations

from mal_copilot.lco.models import Diagnostic, Severity, ValidationResult
from mal_copilot.stages.common.language import LanguageView
from mal_copilot.stages.stage1_dsl.mal_schema import TTC_ARITY
from mal_copilot.stages.stage2_instance.models import InstanceSpec
from mal_copilot.stages.stage3_sim.config_schema import SimulationConfig, StepRef
from mal_copilot.storage.base import sha256_hex

VERSION = "1.0"


def _d(
    code: str, message: str, location: str | None = None, severity: Severity = Severity.ERROR
) -> Diagnostic:
    return Diagnostic(severity=severity, code=code, message=message, location=location)


def distribution_problem(name: str, params: list[float]) -> str | None:
    expected = TTC_ARITY.get(name, 0)
    if len(params) != expected:
        return f"{name} expects {expected} parameter(s), got {len(params)}"
    from mal_copilot.validators.maltoolbox_env import maltoolbox_modules

    maltoolbox_modules()  # configure before importing the compiler module
    from maltoolbox.language.compiler.distributions import Distributions

    try:
        Distributions.validate(name, params)
    except Exception as exc:
        return str(exc)
    return None


class SimConfigValidator:
    name = "sim_config"

    def __init__(
        self, view: LanguageView, spec: InstanceSpec, max_iterations: int, max_horizon: float
    ) -> None:
        self.view = view
        self.spec = spec
        self.max_iterations = max_iterations
        self.max_horizon = max_horizon
        self.types = {a.id: a.type for a in spec.assets}

    def _step(self, ref: StepRef, location: str) -> list[Diagnostic]:
        if ref.asset_id not in self.types:
            return [_d("SIM_UNKNOWN_ASSET", f"unknown asset '{ref.asset_id}'", location)]
        type_view = self.view.types[self.types[ref.asset_id]]
        if ref.attack_step not in type_view.steps:
            return [
                _d(
                    "SIM_UNKNOWN_STEP",
                    f"'{ref.attack_step}' is not an attack step of {type_view.name}",
                    location,
                )
            ]
        return []

    def _defense(self, asset_id: str, defense: str, location: str) -> list[Diagnostic]:
        if asset_id not in self.types:
            return [_d("SIM_UNKNOWN_ASSET", f"unknown asset '{asset_id}'", location)]
        type_view = self.view.types[self.types[asset_id]]
        if defense not in type_view.defenses:
            return [_d("SIM_UNKNOWN_DEFENSE", f"'{defense}' is not a defense of {type_view.name}", location)]
        return []

    def check(self, config: SimulationConfig) -> list[Diagnostic]:
        found: list[Diagnostic] = []
        if not config.entry_points():
            found.append(_d("SIM_NO_ATTACKER", "at least one attacker with an entry point is required"))
        if not config.targets:
            found.append(_d("SIM_NO_TARGET", "at least one target is required"))
        for i, attacker in enumerate(config.attackers):
            for j, ref in enumerate(attacker.entry_points):
                found += self._step(ref, f"attackers[{i}].entry_points[{j}]")
        for i, ref in enumerate(config.targets):
            found += self._step(ref, f"targets[{i}]")
        for i, d in enumerate(config.defense_states):
            found += self._defense(d.asset_id, d.defense, f"defense_states[{i}]")
        names = set()
        for i, variant in enumerate(config.variants):
            if variant.name in names or variant.name == "baseline":
                found.append(
                    _d(
                        "SIM_DUPLICATE_VARIANT",
                        f"variant name '{variant.name}' is not unique",
                        f"variants[{i}]",
                    )
                )
            names.add(variant.name)
            for j, d in enumerate(variant.defense_states):
                found += self._defense(d.asset_id, d.defense, f"variants[{i}].defense_states[{j}]")
        for i, o in enumerate(config.ttc_overrides):
            loc = f"ttc_overrides[{i}]"
            if (o.asset_id is None) == (o.asset_type is None):
                found.append(_d("SIM_OVERRIDE_TARGET", "set exactly one of asset_id and asset_type", loc))
            elif o.asset_id is not None:
                found += self._step(StepRef(asset_id=o.asset_id, attack_step=o.attack_step), loc)
            elif o.asset_type not in self.view.types:
                found.append(_d("SIM_UNKNOWN_TYPE", f"unknown asset type '{o.asset_type}'", loc))
            elif o.attack_step not in self.view.types[o.asset_type].steps:
                found.append(
                    _d("SIM_UNKNOWN_STEP", f"'{o.attack_step}' is not a step of {o.asset_type}", loc)
                )
            problem = distribution_problem(o.distribution.distribution, o.distribution.parameters)
            if problem:
                found.append(_d("SIM_INVALID_DISTRIBUTION", problem, loc))
        mc = config.monte_carlo
        if not 1 <= mc.iterations <= self.max_iterations:
            found.append(
                _d("SIM_ITERATIONS_BOUNDS", f"iterations must be in 1..{self.max_iterations}", "monte_carlo")
            )
        if not 0 < mc.time_horizon <= self.max_horizon:
            found.append(
                _d("SIM_HORIZON_BOUNDS", f"time_horizon must be in (0, {self.max_horizon}]", "monte_carlo")
            )
        if not any(d.severity == Severity.ERROR for d in found):
            found += self._reachability(config)
        return found

    def _reachability(self, config: SimulationConfig) -> list[Diagnostic]:
        from mal_copilot.stages.stage3_sim.engine import build_graph, reachable_ignoring_ttc

        graph = build_graph(self.view, self.spec, config)
        entries = [e.key for e in config.entry_points()]
        reachable = reachable_ignoring_ttc(graph, entries)
        found = []
        for target in config.targets:
            if target.key in entries:
                found.append(
                    _d(
                        "SIM_ENTRY_IS_TARGET",
                        f"{target.key} is also an entry point",
                        severity=Severity.WARNING,
                    )
                )
            elif target.key not in reachable:
                found.append(
                    _d(
                        "SIM_TARGET_UNREACHABLE",
                        f"{target.key} is not reachable from the entry points",
                        severity=Severity.WARNING,
                    )
                )
        return found

    def validate(self, config: SimulationConfig, artifact_bytes: bytes) -> ValidationResult:
        return ValidationResult.from_diagnostics(
            self.name, VERSION, sha256_hex(artifact_bytes), self.check(config)
        )
