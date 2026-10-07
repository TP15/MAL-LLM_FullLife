"""Stage adapter for stage 3 (primary artifact: simulation configuration JSON)."""

from __future__ import annotations

from mal_copilot.lco import ids
from mal_copilot.lco.models import ArtifactKind, LifecycleContext, StageId
from mal_copilot.stages.stage3_sim.config_schema import SimulationConfig


class SimulationAdapter:
    stage = StageId.SIMULATION
    primary_kind = ArtifactKind.SIM_CONFIG

    def elements(self, artifact_bytes: bytes) -> set[str]:
        config = SimulationConfig.model_validate_json(artifact_bytes)
        refs = [*config.entry_points(), *config.targets]
        result = {ids.instance_step(r.asset_id, r.attack_step) for r in refs}
        result |= {ids.instance_asset(d.asset_id) for d in config.defense_states}
        return result

    def digest_material(self, lco: LifecycleContext, artifact_bytes: bytes) -> str:
        return self.render_tier0(artifact_bytes)

    def render_tier0(self, artifact_bytes: bytes) -> str:
        return SimulationConfig.model_validate_json(artifact_bytes).model_dump_json(indent=1)
