"""Stage adapter for stage 1 (primary artifact: ``.mal`` source)."""

from __future__ import annotations

from mal_copilot.lco.models import ArtifactKind, LifecycleContext, StageId
from mal_copilot.stages.common.language import LanguageView
from mal_copilot.validators.malc import compile_base_section, split_base


class DslAdapter:
    stage = StageId.DSL
    primary_kind = ArtifactKind.MAL_SOURCE

    def elements(self, artifact_bytes: bytes) -> set[str]:
        return LanguageView.from_source(artifact_bytes.decode("utf-8")).elements()

    def digest_material(self, lco: LifecycleContext, artifact_bytes: bytes) -> str:
        return LanguageView.from_source(artifact_bytes.decode("utf-8")).summary()

    def render_tier0(self, artifact_bytes: bytes) -> str:
        """The generated language verbatim; an imported base language (D-039) as a compact summary.

        The flattened base can be thousands of lines (coreLang: ~2000); downstream copilots need its
        asset types, steps and fields, not its source text.
        """
        source = artifact_bytes.decode("utf-8")
        extension, base = split_base(source)
        if base is None:
            return source
        spec = compile_base_section(base)
        if spec is None:
            return source
        header = base.split("\n", 1)[0]
        lines = [extension.rstrip("\n"), "", header, "// (base language shown as a summary, not verbatim)"]
        for asset in sorted(spec["assets"], key=lambda a: a["name"]):
            head = f"// {'abstract ' if asset.get('isAbstract') else ''}asset {asset['name']}"
            if asset.get("superAsset"):
                head += f" extends {asset['superAsset']}"
            steps = ", ".join(
                ("#" if s["type"] == "defense" else "&" if s["type"] == "and" else "|") + s["name"]
                for s in asset["attackSteps"]
            )
            lines.append(head + (f": {steps}" if steps else ""))
        for a in spec["associations"]:
            lines.append(
                f"// {a['leftAsset']} [{a['leftField']}] <-- {a['name']} --> "
                f"[{a['rightField']}] {a['rightAsset']}"
            )
        return "\n".join(lines) + "\n"
