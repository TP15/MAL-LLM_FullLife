"""Stage adapter for stage 1 (primary artifact: ``.mal`` source)."""

from __future__ import annotations

from mal_copilot.lco.models import ArtifactKind, LifecycleContext, StageId
from mal_copilot.stages.common.language import LanguageView


class DslAdapter:
    stage = StageId.DSL
    primary_kind = ArtifactKind.MAL_SOURCE

    def elements(self, artifact_bytes: bytes) -> set[str]:
        return LanguageView.from_source(artifact_bytes.decode("utf-8")).elements()

    def digest_material(self, lco: LifecycleContext, artifact_bytes: bytes) -> str:
        return LanguageView.from_source(artifact_bytes.decode("utf-8")).summary()

    def render_tier0(self, artifact_bytes: bytes) -> str:
        return artifact_bytes.decode("utf-8")
