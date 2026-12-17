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
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from mal_copilot.evaluation.cases import Case
from mal_copilot.evaluation.language import compiled_spec
from mal_copilot.lco.models import ArtifactKind, DesignDecision, LifecycleContext, StageId
from mal_copilot.storage.base import BlobStore

ProbeResult = Literal["holds", "does_not_hold", "not_applicable"]
CITATION = re.compile(r"\bD-\d{3,}\b")


class ReferenceDecision(BaseModel):
    """A fixed stage-1 design decision of a lifecycle case's reference language (D-079)."""

    model_config = ConfigDict(extra="forbid")

    key: str
    summary: str
    rationale: str
    assumptions: list[str] = Field(default_factory=list)
    affected_elements: list[str] = Field(default_factory=list)


class Counter(BaseModel):
    """How a downstream artefact looks when it follows the counter-convention (B-OVR)."""

    model_config = ConfigDict(extra="forbid")

    predicate: str
    params: dict[str, Any] = Field(default_factory=dict)


class OverrideSpec(BaseModel):
    """B-OVR: the reference decision overridden at gate 1, its probe and the counter-convention (D-079)."""

    model_config = ConfigDict(extra="forbid")

    decision: str  # key of a reference decision
    probe: str  # probe that binds to it
    reason: str
    replacement: ReferenceDecision  # recorded as the new human-directed stage-1 decision
    counter: Counter


class ReferenceDecisions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[ReferenceDecision]
    override: OverrideSpec | None = None

    def summaries(self) -> dict[str, str]:
        out = {d.key: d.summary for d in self.decisions}
        if self.override is not None:
            out[self.override.replacement.key] = self.override.replacement.summary
        return out


def load_reference_decisions(path: Path) -> ReferenceDecisions:
    return ReferenceDecisions.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


def reference_decisions(case: Case) -> ReferenceDecisions | None:
    """The case's ``reference_decisions`` file, if it has one."""
    if not case.has_reference("reference_decisions"):
        return None
    return load_reference_decisions(case.reference_path("reference_decisions"))


def reference_summaries(case: Case) -> dict[str, str]:
    ref = reference_decisions(case)
    return ref.summaries() if ref else {}


class Upstream(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: StageId
    #: key of a reference decision (``references/decisions.yaml``); matched by its exact summary
    ref: str | None = None
    elements_any: list[str] = Field(default_factory=list)
    summary_contains: str | None = None

    def find(
        self,
        decisions: list[DesignDecision],
        refs: dict[str, str] | None = None,
        include_inactive: bool = False,
    ) -> DesignDecision | None:
        for d in decisions:
            if d.stage != self.stage or (d.status != "active" and not include_inactive):
                continue
            if self.ref is not None and (refs or {}).get(self.ref) != d.summary:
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


def probe_input(lco: LifecycleContext, blobs: BlobStore, before: datetime | None = None) -> ProbeInput:
    """Downstream artefacts of ``lco``: the latest versions, or the latest created before ``before`` (B-OVR:
    the artefacts as they were when the gate override happened)."""

    def text(stage: StageId, kind: ArtifactKind) -> str | None:
        if before is None:
            return artefact_text(lco, blobs, stage, kind)
        found = [a for a in lco.artifacts if a.stage == stage and a.kind == kind and a.created_at < before]
        art = max(found, key=lambda a: (a.created_at, a.version)) if found else None
        return blobs.get(art.blob_uri, art.sha256).decode("utf-8") if art else None

    def js(stage: StageId, kind: ArtifactKind) -> dict[str, Any] | None:
        raw = text(stage, kind)
        return json.loads(raw) if raw else None

    report = text(StageId.SIMULATION, ArtifactKind.ANALYST_REPORT)
    return ProbeInput(
        instance_model=js(StageId.INSTANCE, ArtifactKind.INSTANCE_MODEL),
        gap_report=js(StageId.INSTANCE, ArtifactKind.GAP_REPORT),
        sim_config=js(StageId.SIMULATION, ArtifactKind.SIM_CONFIG),
        report=report,
        subtypes=subtypes(text(StageId.DSL, ArtifactKind.MAL_SOURCE)),
        report_citations=set(CITATION.findall(report or "")),
    )


def evaluate(
    probe: Probe,
    lco: LifecycleContext,
    inp: ProbeInput,
    eval_dir: Path,
    refs: dict[str, str] | None = None,
) -> tuple[ProbeResult, str | None]:
    upstream = probe.upstream.find(lco.decisions, refs)
    if upstream is None:
        return "not_applicable", None
    inp.upstream_id = upstream.decision_id
    result = predicates(eval_dir)[probe.predicate](inp, probe.params)
    if result is None:
        return "not_applicable", upstream.decision_id
    return ("holds" if result else "does_not_hold"), upstream.decision_id
