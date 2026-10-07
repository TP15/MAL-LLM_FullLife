"""Command-line interface: ``mal-copilot`` (or ``python -m mal_copilot.cli``).

Examples::

    mal-copilot e2e --case cases/demo --llm fake            # offline, reproducible case study
    mal-copilot e2e --case cases/demo --llm anthropic       # same pipeline with Claude
    mal-copilot dsl generate --prompt-file cti.md           # stage 1 only -> prints run id
    mal-copilot gate approve <run> --stage dsl
    mal-copilot runs show <run>
    mal-copilot context <run> --stage instance --task "..." # inspect the assembled context
    mal-copilot ledger <run> --csv ledger.csv               # token ledger for the evaluation
"""

from __future__ import annotations

import json
from pathlib import Path

import typer

from mal_copilot.config import Settings, get_settings
from mal_copilot.lco import protocol
from mal_copilot.lco.assembler import assemble
from mal_copilot.lco.export import export_run, import_run
from mal_copilot.lco.models import ArtifactKind, StageId
from mal_copilot.pipeline import Copilots, build_copilots, ledger_csv, run_case, write_outputs

app = typer.Typer(help="LLM copilots across the MAL lifecycle.", no_args_is_help=True)
runs_app = typer.Typer(help="Inspect, export and import runs.", no_args_is_help=True)
dsl_app = typer.Typer(help="Stage 1: MAL language.", no_args_is_help=True)
instance_app = typer.Typer(help="Stage 2: instance model.", no_args_is_help=True)
sim_app = typer.Typer(help="Stage 3: simulation and report.", no_args_is_help=True)
gate_app = typer.Typer(help="Human gate decisions.", no_args_is_help=True)
for sub, name in (
    (runs_app, "runs"),
    (dsl_app, "dsl"),
    (instance_app, "instance"),
    (sim_app, "sim"),
    (gate_app, "gate"),
):
    app.add_typer(sub, name=name)


def _copilots(llm: str | None = None, fixtures: Path | None = None) -> Copilots:
    settings = get_settings()
    updates: dict[str, object] = {}
    if llm:
        updates["llm_provider"] = llm
    if fixtures:
        updates["fake_fixtures_dir"] = str(fixtures)
    return build_copilots(settings.model_copy(update=updates) if updates else settings)


def _print(obj: object) -> None:
    if hasattr(obj, "model_dump_json"):
        typer.echo(obj.model_dump_json(indent=2))
    else:
        typer.echo(json.dumps(obj, indent=2, default=str))


# ---- runs ------------------------------------------------------------------------------------


@runs_app.command("list")
def runs_list() -> None:
    for s in _copilots().repo.list_runs():
        typer.echo(
            f"{s.run_id}  {s.created_at:%Y-%m-%d %H:%M}  "
            + " ".join(f"{k.value}={v.value}" for k, v in s.stage_status.items())
            + f"  {s.intent_preview!r}"
        )


@runs_app.command("show")
def runs_show(run_id: str) -> None:
    lco = _copilots().repo.get_run(run_id)
    typer.echo(f"Run {run_id}")
    for stage in StageId:
        typer.echo(f"  {stage.value:<10} {lco.status(stage).value}")
    typer.echo("Artifacts:")
    for a in lco.artifacts:
        state = "-" if a.validation is None else ("passed" if a.validation.passed else "FAILED")
        typer.echo(f"  {a.stage.value:<10} {a.kind.value:<15} v{a.version:<3} {state:<7} {a.sha256[:12]}")
    typer.echo("Decisions:")
    for d in lco.decisions:
        typer.echo(f"  {d.decision_id} [{d.stage.value}] ({d.status}) {d.summary}")
    typer.echo("Gate events:")
    for e in lco.gate_events:
        typer.echo(f"  {e.event_id} {e.stage.value} {e.action.value} by {e.actor}: {e.comment or ''}")


@runs_app.command("export")
def runs_export(run_id: str, out: Path = typer.Option(...), with_blobs: bool = True) -> None:
    c = _copilots()
    out.write_text(json.dumps(export_run(c.repo, c.blobs, run_id, with_blobs), indent=1), encoding="utf-8")
    typer.echo(f"exported to {out}")


@runs_app.command("import")
def runs_import(path: Path) -> None:
    c = _copilots()
    typer.echo(import_run(c.repo, c.blobs, json.loads(path.read_text(encoding="utf-8"))))


@app.command()
def context(
    run_id: str,
    stage: StageId = typer.Option(...),
    task: str = "",
    focus: str = typer.Option("", help="comma-separated element names"),
) -> None:
    """Print the assembled Tier 0/1 context for a stage (debugging)."""
    c = _copilots()
    focus_set = {f.strip() for f in focus.split(",") if f.strip()} or None
    typer.echo(assemble(c.repo.get_run(run_id), c.blobs, stage, task, focus_set).render())


@app.command()
def ledger(run_id: str, csv: Path | None = typer.Option(None, "--csv")) -> None:
    """Token ledger of a run (input for the cost/efficiency evaluation)."""
    text = ledger_csv(_copilots().repo, run_id)
    if csv:
        csv.write_text(text, encoding="utf-8")
    else:
        typer.echo(text)


# ---- stages ----------------------------------------------------------------------------------


@dsl_app.command("generate")
def dsl_generate(
    prompt_file: Path,
    attach: list[Path] = typer.Option([], "--attach"),
    run_id: str | None = None,
    llm: str | None = None,
) -> None:
    files = [(p.name, p.read_bytes()) for p in attach]
    _print(_copilots(llm).dsl.generate(prompt_file.read_text(encoding="utf-8"), files, run_id))


@dsl_app.command("refine")
def dsl_refine(run_id: str, instruction: str, llm: str | None = None) -> None:
    _print(_copilots(llm).dsl.refine(run_id, instruction))


@instance_app.command("generate")
def instance_generate(run_id: str, description_file: Path, llm: str | None = None) -> None:
    _print(_copilots(llm).instance.generate(run_id, description_file.read_text(encoding="utf-8")))


@instance_app.command("show")
def instance_show(run_id: str, out: Path | None = None) -> None:
    """Asset/link tables, a mermaid graph and the gap report of the current instance model."""
    current = _copilots().instance.current(run_id)
    if current is None:
        typer.echo("no instance model")
        raise typer.Exit(code=1)
    spec, report = current
    lines = ["| Asset | Name | Type | Defenses |", "|---|---|---|---|"]
    lines += [
        f"| {a.id} | {a.name} | {a.type} | "
        + ", ".join(f"{d.name}={'on' if d.enabled else 'off'}" for d in a.defenses)
        + " |"
        for a in spec.assets
    ]
    lines += ["", "| Source | Field | Target |", "|---|---|---|"]
    lines += [f"| {link.source_id} | {link.field} | {link.target_id} |" for link in spec.links]
    mermaid = ["graph LR"] + [f'  {a.id.replace("-", "_")}["{a.id}: {a.type}"]' for a in spec.assets]
    mermaid += [
        f"  {link.source_id.replace('-', '_')} -- {link.field} --> {link.target_id.replace('-', '_')}"
        for link in spec.links
    ]
    text = "\n".join(lines) + "\n\n```mermaid\n" + "\n".join(mermaid) + "\n```\n\n" + report.to_markdown()
    if out:
        out.write_text(text, encoding="utf-8")
    typer.echo(text)


@sim_app.command("configure")
def sim_configure(run_id: str, intent_file: Path, llm: str | None = None) -> None:
    _print(_copilots(llm).simulation.configure(run_id, intent_file.read_text(encoding="utf-8")))


@sim_app.command("run")
def sim_run(run_id: str) -> None:
    _print(_copilots().simulation.run_simulation(run_id)["flat"])


@sim_app.command("report")
def sim_report(run_id: str, llm: str | None = None) -> None:
    c = _copilots(llm)
    result = c.simulation.write_report(run_id)
    typer.echo(c.simulation.render_report(run_id) if result.passed else result.model_dump_json(indent=2))


# ---- gates -----------------------------------------------------------------------------------


@gate_app.command("approve")
def gate_approve(
    run_id: str, stage: StageId = typer.Option(...), actor: str = "analyst", comment: str | None = None
) -> None:
    _print(_copilots().service(stage).approve(run_id, actor, comment))


@gate_app.command("override")
def gate_override(
    run_id: str,
    stage: StageId = typer.Option(...),
    decisions: str = typer.Option(...),
    reason: str = typer.Option(...),
    actor: str = "analyst",
) -> None:
    ids = [d.strip() for d in decisions.split(",") if d.strip()]
    _print(_copilots().service(stage).override(run_id, actor, ids, reason))


@gate_app.command("reopen")
def gate_reopen(
    run_id: str, stage: StageId = typer.Option(...), reason: str = typer.Option(...), actor: str = "analyst"
) -> None:
    c = _copilots()
    _print(protocol.reopen(c.repo, run_id, stage, actor, reason))


@app.command("export-handoff")
def export_handoff(run_id: str, stage: StageId = typer.Option(...), out: Path = typer.Option(...)) -> None:
    """Write the hand-over package of an approved stage (artifacts, digest, decisions, glossary)."""
    c = _copilots()
    lco = c.repo.get_run(run_id)
    out.mkdir(parents=True, exist_ok=True)
    kinds = {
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
    for kind, name in kinds[stage]:
        artifact = lco.latest_artifact(stage, kind)
        if artifact:
            (out / name).write_bytes(c.blobs.get(artifact.blob_uri, artifact.sha256))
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
        (out / name).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    typer.echo(f"hand-over package written to {out}")


@app.command()
def e2e(
    case: Path = typer.Option(Path("cases/demo")),
    llm: str = "fake",
    out: Path = Path("out"),
    storage: str = "memory",
) -> None:
    """End-to-end case study: CTI -> language -> instance -> config -> simulation -> report."""
    settings: Settings = get_settings().model_copy(update={"llm_provider": llm, "storage_backend": storage})
    if llm == "fake":
        settings = settings.model_copy(update={"fake_fixtures_dir": str(case / "fixtures")})
    copilots = build_copilots(settings)
    path = run_case(copilots, case, out)
    typer.echo(f"case study finished - outputs in {path}")


@app.command("write-outputs")
def write_outputs_cmd(run_id: str, out: Path = Path("out")) -> None:
    write_outputs(_copilots(), run_id, out / run_id)


if __name__ == "__main__":  # pragma: no cover
    app()
