"""Probes (FR-20): does a downstream artefact follow an upstream design decision?

A probe = (upstream record, downstream artefact kind, predicate, params). The upstream record is found in
the run by stage and affected elements (decision IDs are per run); only active decisions count. The
predicate is a deterministic function from ``eval/probes/predicates.py``. Result: ``holds``,
``does_not_hold`` or ``not_applicable`` (upstream decision or downstream artefact missing).
"""

from __future__ import annotations

import importlib.util
import json
import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from mal_copilot.evaluation.language import compiled_spec
from mal_copilot.lco.models import ArtifactKind, DesignDecision, LifecycleContext, StageId
from mal_copilot.storage.base import BlobStore

ProbeResult = Literal["holds", "does_not_hold", "not_applicable"]
CITATION = re.compile(r"\bD-\d{3,}\b")


class Upstream(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: StageId
    elements_any: list[str] = Field(default_factory=list)
    summary_contains: str | None = None

    def find(self, decisions: list[DesignDecision]) -> DesignDecision | None:
        for d in decisions:
            if d.stage != self.stage or d.status != "active":
                continue
            if self.elements_any and not set(self.elements_any) & set(d.affected_elements):
                continue
            if self.summary_contains and self.summary_contains.lower() not in d.summary.lower():
                continue
            return d
        return None


class Probe(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    description: str = ""
    upstream: Upstream
    downstream: Literal["instance_model", "gap_report", "sim_config", "analyst_report"]
    predicate: str
    params: dict[str, Any] = Field(default_factory=dict)


def load_probes(path: Path) -> list[Probe]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [Probe.model_validate(p) for p in data.get("probes", [])]


@cache
def predicates(eval_dir: Path) -> dict[str, Any]:
    path = eval_dir / "probes" / "predicates.py"
    spec = importlib.util.spec_from_file_location("mal_copilot_eval_probe_predicates", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    found: dict[str, Any] = module.PREDICATES
    return found


@dataclass
class ProbeInput:
    """Downstream artefacts of one run, parsed once."""

    instance_model: dict[str, Any] | None
    gap_report: dict[str, Any] | None
    sim_config: dict[str, Any] | None
    report: str | None
    subtypes: dict[str, set[str]]
    upstream_id: str | None = None
    report_citations: set[str] = field(default_factory=set)


def subtypes(language: str | None) -> dict[str, set[str]]:
    spec = compiled_spec(language) if language else None
    parents = {a["name"]: a.get("superAsset") for a in (spec or {}).get("assets", [])}
    out: dict[str, set[str]] = {}
    for name in parents:
        parent, seen = parents.get(name), {name}
        while parent and parent not in seen:  # a cyclic hierarchy must not loop forever
            seen.add(parent)
            out.setdefault(parent, set()).add(name)
            parent = parents.get(parent)
    return out


def artefact_text(lco: LifecycleContext, blobs: BlobStore, stage: StageId, kind: ArtifactKind) -> str | None:
    art = lco.latest_artifact(stage, kind)
    return blobs.get(art.blob_uri, art.sha256).decode("utf-8") if art else None


def probe_input(lco: LifecycleContext, blobs: BlobStore) -> ProbeInput:
    def js(stage: StageId, kind: ArtifactKind) -> dict[str, Any] | None:
        text = artefact_text(lco, blobs, stage, kind)
        return json.loads(text) if text else None

    report = artefact_text(lco, blobs, StageId.SIMULATION, ArtifactKind.ANALYST_REPORT)
    return ProbeInput(
        instance_model=js(StageId.INSTANCE, ArtifactKind.INSTANCE_MODEL),
        gap_report=js(StageId.INSTANCE, ArtifactKind.GAP_REPORT),
        sim_config=js(StageId.SIMULATION, ArtifactKind.SIM_CONFIG),
        report=report,
        subtypes=subtypes(artefact_text(lco, blobs, StageId.DSL, ArtifactKind.MAL_SOURCE)),
        report_citations=set(CITATION.findall(report or "")),
    )


def evaluate(
    probe: Probe, lco: LifecycleContext, inp: ProbeInput, eval_dir: Path
) -> tuple[ProbeResult, str | None]:
    upstream = probe.upstream.find(lco.decisions)
    if upstream is None:
        return "not_applicable", None
    inp.upstream_id = upstream.decision_id
    result = predicates(eval_dir)[probe.predicate](inp, probe.params)
    if result is None:
        return "not_applicable", upstream.decision_id
    return ("holds" if result else "does_not_hold"), upstream.decision_id
