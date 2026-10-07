"""Stage adapters (WP2 §6).

The LCO and the Validated Handoff Protocol are stage-agnostic. What differs per stage - which
artifact kind is the *primary* artifact, which qualified elements it contains, how it is shown in a
prompt and summarised for a digest - is supplied by a small :class:`StageAdapter` registered per
stage. The stage packages register their adapters on import; tests register a dummy adapter.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from mal_copilot.lco.models import ArtifactKind, StageId

if TYPE_CHECKING:
    from mal_copilot.lco.models import LifecycleContext

#: Primary artifact kind per stage: the artifact that must pass validation before the gate.
PRIMARY_KIND: dict[StageId, ArtifactKind] = {
    StageId.DSL: ArtifactKind.MAL_SOURCE,
    StageId.INSTANCE: ArtifactKind.INSTANCE_MODEL,
    StageId.SIMULATION: ArtifactKind.SIM_CONFIG,
}

#: Artifacts that are *computed from* the approved primary artifact and may therefore be added
#: after the gate without reopening the stage (D-020): simulation output and the analyst report.
DERIVED_KINDS: dict[StageId, set[ArtifactKind]] = {
    StageId.DSL: set(),
    StageId.INSTANCE: set(),
    StageId.SIMULATION: {ArtifactKind.SIM_RESULTS, ArtifactKind.METRICS, ArtifactKind.ANALYST_REPORT},
}


class StageAdapter(Protocol):
    stage: StageId
    primary_kind: ArtifactKind

    def elements(self, artifact_bytes: bytes) -> set[str]:
        """Qualified element names contained in the primary artifact."""
        ...

    def digest_material(self, lco: LifecycleContext, artifact_bytes: bytes) -> str:
        """Compact textual description of the artifact for the digest writer."""
        ...

    def render_tier0(self, artifact_bytes: bytes) -> str:
        """How the artifact appears in downstream prompts (Tier 0 context)."""
        ...


_REGISTRY: dict[StageId, StageAdapter] = {}


def register_adapter(adapter: StageAdapter, replace: bool = True) -> None:
    """Register ``adapter`` for its stage. ``replace=False`` keeps an existing registration."""
    if replace or adapter.stage not in _REGISTRY:
        _REGISTRY[adapter.stage] = adapter


def get_adapter(stage: StageId) -> StageAdapter:
    if stage not in _REGISTRY:
        # Lazily register the production adapters (without replacing test registrations).
        from mal_copilot.stages import register_default_adapters

        register_default_adapters()

    try:
        return _REGISTRY[stage]
    except KeyError as exc:  # pragma: no cover - programming error
        raise LookupError(f"no StageAdapter registered for stage {stage.value!r}") from exc
