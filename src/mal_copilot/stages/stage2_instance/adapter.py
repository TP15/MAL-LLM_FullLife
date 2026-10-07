"""Stage adapter for stage 2 (primary artifact: mal-toolbox instance model JSON)."""

from __future__ import annotations

import json
from typing import Any

from mal_copilot.lco import ids
from mal_copilot.lco.models import ArtifactKind, LifecycleContext, StageId


def render_instance(data: dict[str, Any]) -> str:
    """Compact, deterministic text form of a mal-toolbox model (one line per asset)."""
    names = {str(k): v["name"] for k, v in data["assets"].items()}
    lines = []
    for key in sorted(data["assets"], key=int):
        entry = data["assets"][key]
        line = f"inst:{entry['name']} [{entry['type']}]"
        if entry.get("extras", {}).get("display_name"):
            line += f' "{entry["extras"]["display_name"]}"'
        defenses = entry.get("defenses", {})
        if defenses:
            line += (
                " defenses{"
                + ", ".join(f"{n}={'on' if float(v) >= 0.5 else 'off'}" for n, v in sorted(defenses.items()))
                + "}"
            )
        for field, targets in sorted(entry.get("associated_assets", {}).items()):
            line += f" {field}=[{', '.join(sorted(names[str(t)] for t in targets))}]"
        lines.append(line)
    return "\n".join(lines)


class InstanceAdapter:
    stage = StageId.INSTANCE
    primary_kind = ArtifactKind.INSTANCE_MODEL

    def elements(self, artifact_bytes: bytes) -> set[str]:
        data = json.loads(artifact_bytes)
        return {ids.instance_asset(v["name"]) for v in data["assets"].values()}

    def digest_material(self, lco: LifecycleContext, artifact_bytes: bytes) -> str:
        return render_instance(json.loads(artifact_bytes))

    def render_tier0(self, artifact_bytes: bytes) -> str:
        return render_instance(json.loads(artifact_bytes))
