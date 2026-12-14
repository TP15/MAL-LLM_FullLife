"""Wiring: build all services of the pipeline from :class:`~mal_copilot.config.Settings`.

Also provides :func:`run_case`, the end-to-end case-study driver used by ``mal-copilot e2e``:
CTI text -> language -> instance model -> simulation config -> simulation -> report, with
automatic gate approvals (**for case studies only** - in normal use a human approves each gate).
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass
from pathlib import Path

from mal_copilot.analysis.report import AnalysisRequest, ToolboxReport, analyse_files
from mal_copilot.config import Settings
from mal_copilot.lco import protocol
from mal_copilot.lco.branch import branch_run
from mal_copilot.lco.export import export_run
from mal_copilot.lco.models import ArtifactKind, GateEvent, StageId
from mal_copilot.llm.base import LLMClient
from mal_copilot.llm.factory import build_llm
from mal_copilot.stages.common.base import StageService
from mal_copilot.stages.stage1_dsl.service import Stage1Service
from mal_copilot.stages.stage2_instance.service import Stage2Service
from mal_copilot.stages.stage3_sim.config_schema import SimulationConfig
from mal_copilot.stages.stage3_sim.report import render_html
from mal_copilot.stages.stage3_sim.service import Stage3Service
from mal_copilot.storage.base import BlobStore
from mal_copilot.storage.factory import build_storage
from mal_copilot.storage.repository import LCORepository


@dataclass
class Copilots:
    settings: Settings
    repo: LCORepository
    blobs: BlobStore
    llm: LLMClient
    dsl: Stage1Service
    instance: Stage2Service
    simulation: Stage3Service

    def service(self, stage: StageId) -> StageService:
        services: dict[StageId, StageService] = {
            StageId.DSL: self.dsl,
            StageId.INSTANCE: self.instance,
            StageId.SIMULATION: self.simulation,
        }
        return services[stage]


def build_copilots(settings: Settings, llm: LLMClient | None = None) -> Copilots:
    repo, blobs = build_storage(settings)
    client = llm or build_llm(settings, repo, blobs)
    args = (repo, blobs, client, settings)
    return Copilots(
        settings, repo, blobs, client, Stage1Service(*args), Stage2Service(*args), Stage3Service(*args)
    )


def with_settings(copilots: Copilots, settings: Settings, keep_llm: bool = False) -> Copilots:
    """Services for ``settings`` (e.g. another LLM selection) on the same storage as ``copilots``.

    ``keep_llm`` reuses the LLM client of ``copilots`` (for settings that the client does not use, D-074).
    """
    if settings == copilots.settings:
        return copilots
    from mal_copilot.llm import factory  # looked up at call time (tests replace build_llm)

    client = copilots.llm if keep_llm else factory.build_llm(settings, copilots.repo, copilots.blobs)
    args = (copilots.repo, copilots.blobs, client, settings)
    return Copilots(
        settings,
        copilots.repo,
        copilots.blobs,
        client,
        Stage1Service(*args),
        Stage2Service(*args),
        Stage3Service(*args),
    )


@dataclass
class GoBackResult:
    """Outcome of going back to an earlier gate, in place or in a branch run (D-040, D-041)."""

    run_id: str  # the run in which the stage was reopened (the branch, if one was created)
    source_run_id: str
    branched: bool
    event: GateEvent
    change_request_artifact_id: str | None = None

    def to_json(self) -> dict:
        return {
            "run_id": self.run_id,
            "source_run_id": self.source_run_id,
            "branched": self.branched,
            "event": self.event.model_dump(mode="json"),
            "change_request_artifact_id": self.change_request_artifact_id,
        }


def send_back_gaps(
    copilots: Copilots,
    run_id: str,
    actor: str,
    components: list[str] | None = None,
    include_diagnostics: bool = True,
    note: str | None = None,
    branch: bool = False,
    name: str | None = None,
) -> GoBackResult:
    """Send the gaps (and errors) of stage 2 back to gate 1 (D-040).

    In place, stage 1 is reopened in ``run_id`` and the work of stage 2 and 3 is retired (D-039).
    With ``branch``, ``run_id`` stays unchanged: a branch run with stage 1 is created (D-041) and
    reopened instead. The stage-1 copilot is *not* called here - see
    :meth:`Stage1Service.apply_change_request` - so this step needs no LLM and never fails half-way.
    """
    request = copilots.instance.change_request(run_id, actor, components, include_diagnostics, note)
    summary = request.summary()[: copilots.settings.caps.comment]
    target = run_id
    protocol.require_send_back(copilots.repo.get_run(run_id), StageId.INSTANCE, StageId.DSL)
    if branch:
        target = branch_run(copilots.repo, copilots.blobs, run_id, StageId.DSL, actor, summary, name)
    event, artifact = protocol.send_back(
        copilots.repo,
        copilots.blobs,
        target,
        StageId.INSTANCE,
        StageId.DSL,
        actor,
        summary,
        request.model_dump_json(indent=2).encode(),
        in_branch=branch,
    )
    return GoBackResult(target, run_id, branch, event, artifact.artifact_id)


def reopen(
    copilots: Copilots,
    run_id: str,
    stage: StageId,
    actor: str,
    reason: str,
    branch: bool = False,
    name: str | None = None,
) -> GoBackResult:
    """Reopen ``stage`` in place, or in a branch run that leaves ``run_id`` unchanged (D-041)."""
    target = run_id
    if branch:
        protocol.require_reopenable(copilots.repo.get_run(run_id), stage)
        target = branch_run(copilots.repo, copilots.blobs, run_id, stage, actor, reason, name)
    event = protocol.reopen(copilots.repo, target, stage, actor, reason)
    return GoBackResult(target, run_id, branch, event)


def ledger_csv(repo: LCORepository, run_id: str) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        [
            "stage",
            "purpose",
            "provider",
            "model",
            "attempt",
            "succeeded",
            "input_tokens",
            "output_tokens",
            "cached_tokens",
            "latency_ms",
            "timestamp",
            "context_mode",
        ]
    )
    lco = repo.get_run(run_id)
    for e in lco.token_ledger:
        writer.writerow(
            [
                e.stage.value if e.stage else "",
                e.purpose,
                e.provider,
                e.model,
                e.attempt,
                e.succeeded,
                e.input_tokens,
                e.output_tokens,
                e.cached_tokens,
                e.latency_ms,
                e.timestamp.isoformat(),
                lco.context_mode,
            ]
        )
    return out.getvalue()


class CaseFailed(RuntimeError):
    pass


def run_case(copilots: Copilots, case_dir: Path, out_root: Path, actor: str = "case-study") -> Path:
    """Run a case study directory with ``cti.md``, ``system.md`` and ``analysis.md``."""
    cti = (case_dir / "cti.md").read_text(encoding="utf-8")
    system = (case_dir / "system.md").read_text(encoding="utf-8")
    analysis = (case_dir / "analysis.md").read_text(encoding="utf-8")

    def check(result, what: str) -> None:  # type: ignore[no-untyped-def]
        if not result.passed:
            details = "; ".join(d.render() for d in result.diagnostics[:5])
            raise CaseFailed(f"{what} failed after {result.attempts} attempt(s): {details}")

    s1 = copilots.dsl.generate(cti, actor=actor)
    check(s1, "stage 1 (language)")
    run_id = s1.run_id
    copilots.dsl.approve(run_id, actor, "auto-approved for case study")
    check(copilots.instance.generate(run_id, system, actor=actor), "stage 2 (instance model)")
    copilots.instance.approve(run_id, actor, "auto-approved for case study")
    check(copilots.simulation.configure(run_id, analysis, actor=actor), "stage 3 (configuration)")
    copilots.simulation.approve(run_id, actor, "auto-approved for case study")
    copilots.simulation.run_simulation(run_id)
    check(copilots.simulation.write_report(run_id), "stage 3 (report)")

    out = out_root / run_id
    write_outputs(copilots, run_id, out)
    return out


def write_outputs(copilots: Copilots, run_id: str, out: Path) -> None:
    """Write all artifacts of a run in human-readable form plus the full LCO export."""
    out.mkdir(parents=True, exist_ok=True)
    lco = copilots.repo.get_run(run_id)

    def latest(stage: StageId, kind: ArtifactKind) -> bytes | None:
        artifact = lco.latest_artifact(stage, kind)
        return copilots.blobs.get(artifact.blob_uri, artifact.sha256) if artifact else None

    files = {
        "language.mal": latest(StageId.DSL, ArtifactKind.MAL_SOURCE),
        "language.json": latest(StageId.DSL, ArtifactKind.MAL_JSON),
        "instance_model.json": latest(StageId.INSTANCE, ArtifactKind.INSTANCE_MODEL),
        "gap_report.json": latest(StageId.INSTANCE, ArtifactKind.GAP_REPORT),
        "sim_config.json": latest(StageId.SIMULATION, ArtifactKind.SIM_CONFIG),
        "metrics.json": latest(StageId.SIMULATION, ArtifactKind.METRICS),
    }
    for name, data in files.items():
        if data is not None:
            (out / name).write_bytes(data)
    try:
        report = copilots.simulation.render_report(run_id)
        (out / "report.md").write_text(report, encoding="utf-8")
        (out / "report.html").write_text(render_html(report), encoding="utf-8")
    except Exception:  # no validated report (yet)
        pass
    try:
        toolbox = analyse_run(copilots, run_id)
    except (ValueError, LookupError):  # step names that do not resolve - the outputs stay usable
        toolbox = None
    if toolbox is not None and toolbox.analysis is not None:
        (out / "toolbox_analysis.json").write_text(
            toolbox.analysis.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        (out / "toolbox_analysis.md").write_text(toolbox.analysis.to_markdown(), encoding="utf-8")
    (out / "ledger.csv").write_text(ledger_csv(copilots.repo, run_id), encoding="utf-8")
    export = export_run(copilots.repo, copilots.blobs, run_id, include_blobs=True)
    (out / "lco_export.json").write_text(json.dumps(export, indent=1, sort_keys=True), encoding="utf-8")


# ---- hand-over package (WP3 M7) ---------------------------------------------------------------------

HANDOFF_FILES: dict[StageId, list[tuple[ArtifactKind, str]]] = {
    StageId.DSL: [(ArtifactKind.MAL_SOURCE, "language.mal"), (ArtifactKind.MAL_JSON, "mal.json")],
    StageId.INSTANCE: [
        (ArtifactKind.INSTANCE_MODEL, "instance_model.json"),
        (ArtifactKind.GAP_REPORT, "gap_report.json"),
    ],
    StageId.SIMULATION: [
        (ArtifactKind.SIM_CONFIG, "sim_config.json"),
        (ArtifactKind.METRICS, "metrics.json"),
    ],
}


def handoff_package(copilots: Copilots, run_id: str, stage: StageId) -> dict[str, bytes]:
    """Files of the hand-over package of ``stage``: artifacts, digest, decisions, questions, glossary."""
    lco = copilots.repo.get_run(run_id)
    files: dict[str, bytes] = {}
    for kind, name in HANDOFF_FILES[stage]:
        artifact = lco.latest_artifact(stage, kind)
        if artifact:
            files[name] = copilots.blobs.get(artifact.blob_uri, artifact.sha256)
    digest = lco.current_digest(stage)
    payloads = {
        "digest.json": digest.model_dump(mode="json") if digest else None,
        "decisions.json": [d.model_dump(mode="json") for d in lco.decisions if d.stage == stage],
        "open_questions.json": [
            q.model_dump(mode="json") for q in lco.open_questions if q.raised_in_stage == stage
        ],
        "glossary.json": [g.model_dump(mode="json") for g in lco.glossary_for(stage)],
    }
    for name, payload in payloads.items():
        files[name] = json.dumps(payload, indent=2).encode()
    return files


# ---- mal-toolbox analysis of a run (WP4b) ---------------------------------------------------------


def analysis_request(settings: Settings, config: SimulationConfig | None) -> AnalysisRequest:
    """Entry points, targets, defense states and variants of the stage-3 configuration, as full
    step names ``"<asset id>:<step>"`` (the instance model uses the asset id as toolbox name)."""
    request = AnalysisRequest(max_cut_size=settings.analysis_max_cut_size)
    if config is None:
        return request  # entry points from @entrypoint tags, no targets
    request.entry_points = [f"{e.asset_id}:{e.attack_step}" for a in config.attackers for e in a.entry_points]
    request.targets = [f"{t.asset_id}:{t.attack_step}" for t in config.targets]
    request.defense_overrides = {f"{d.asset_id}:{d.defense}": d.enabled for d in config.defense_states}
    request.variants = {
        v.name: {f"{d.asset_id}:{d.defense}": d.enabled for d in v.defense_states} for v in config.variants
    }
    return request


def analyse_run(
    copilots: Copilots, run_id: str, request: AnalysisRequest | None = None
) -> ToolboxReport | None:
    """Validate and analyse the run's instance model with mal-toolbox (``None`` before stage 2).

    Only artifacts that passed their stage validator are used (the latest such version of the
    language, the instance model and the stage-3 configuration): an advisory report must not rest
    on an artifact that failed validation. Without an explicit request, entry points, targets and
    variants come from the configuration, if there is a valid one.
    """
    lco = copilots.repo.get_run(run_id)

    def latest(stage: StageId, kind: ArtifactKind) -> bytes | None:
        valid = [
            a
            for a in lco.artifacts
            if a.stage == stage and a.kind == kind and a.validation is not None and a.validation.passed
        ]
        artifact = max(valid, key=lambda a: a.version) if valid else None
        return copilots.blobs.get(artifact.blob_uri, artifact.sha256) if artifact else None

    language, model = (
        latest(StageId.DSL, ArtifactKind.MAL_SOURCE),
        latest(StageId.INSTANCE, ArtifactKind.INSTANCE_MODEL),
    )
    if language is None or model is None:
        return None
    if request is None:
        config_bytes = latest(StageId.SIMULATION, ArtifactKind.SIM_CONFIG)
        config = SimulationConfig.model_validate_json(config_bytes) if config_bytes else None
        request = analysis_request(copilots.settings, config)
    return analyse_files(language, "language.mal", model, request)[1]
