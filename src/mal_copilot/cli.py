"""Command-line interface: ``mal-copilot`` (or ``python -m mal_copilot.cli``).

Examples::

    mal-copilot e2e --case cases/demo --llm fake            # offline, reproducible case study
    mal-copilot e2e --case cases/demo --llm anthropic       # same pipeline with Claude
    mal-copilot dsl generate --prompt-file cti.md           # stage 1 only -> prints run id
    mal-copilot dsl generate cti.md --base-language https://github.com/mal-lang/coreLang
    mal-copilot gate approve <run> --stage dsl
    mal-copilot runs show <run>
    mal-copilot context <run> --stage instance --task "..." # inspect the assembled context
    mal-copilot ledger <run> --csv ledger.csv               # token ledger for the evaluation
    mal-copilot toolbox validate language.mal model.json    # any mal-toolbox model file
    mal-copilot toolbox analyze language.mal model.json --config sim_config.json --cut a.field=b
"""

from __future__ import annotations

import json
from pathlib import Path

import typer

from mal_copilot.analysis.paths import find_paths
from mal_copilot.analysis.reachability import reach
from mal_copilot.analysis.report import ToolboxReport, analyse_files
from mal_copilot.analysis.semantics import StepGraph
from mal_copilot.analysis.whatif import AssociationCut
from mal_copilot.config import Settings, get_settings
from mal_copilot.eval_cli import eval_app
from mal_copilot.lco import protocol
from mal_copilot.lco.assembler import assemble
from mal_copilot.lco.export import export_run, import_run
from mal_copilot.lco.models import StageId, ValidationResult
from mal_copilot.lco.origin import set_origin
from mal_copilot.pipeline import (
    Copilots,
    analyse_run,
    analysis_request,
    build_copilots,
    handoff_package,
    ledger_csv,
    run_case,
    send_back_gaps,
    write_outputs,
)
from mal_copilot.pipeline import reopen as pipeline_reopen
from mal_copilot.stages.stage3_sim.config_schema import SimulationConfig
from mal_copilot.validators.toolbox_model import ToolboxModelChecker, load_language, parse_model

app = typer.Typer(help="LLM copilots across the MAL lifecycle.", no_args_is_help=True)


@app.callback()
def _main() -> None:
    """LLM copilots across the MAL lifecycle."""
    set_origin("cli")  # gate events of this process come from the command line (D-062)


runs_app = typer.Typer(help="Inspect, export and import runs.", no_args_is_help=True)
dsl_app = typer.Typer(help="Stage 1: MAL language.", no_args_is_help=True)
instance_app = typer.Typer(help="Stage 2: instance model.", no_args_is_help=True)
sim_app = typer.Typer(help="Stage 3: simulation and report.", no_args_is_help=True)
gate_app = typer.Typer(help="Human gate decisions.", no_args_is_help=True)
toolbox_app = typer.Typer(
    help="mal-toolbox: validate instance models and analyse their attack graphs.", no_args_is_help=True
)
for sub, name in (
    (runs_app, "runs"),
    (dsl_app, "dsl"),
    (instance_app, "instance"),
    (sim_app, "sim"),
    (gate_app, "gate"),
    (toolbox_app, "toolbox"),
    (eval_app, "eval"),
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


@runs_app.command("delete")
def runs_delete(
    run_id: str, yes: bool = typer.Option(False, "--yes", help="delete without asking (D-063)")
) -> None:
    c = _copilots()
    lco = c.repo.get_run(run_id)
    if not yes:
        name = lco.name or run_id
        typer.confirm(f"Delete run {name} and all its artifacts? Branches are kept.", abort=True)
    c.repo.delete_run(run_id, c.blobs)
    typer.echo(f"deleted {run_id}")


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
    base_language: str | None = typer.Option(
        None, "--base-language", help="GitHub link of an existing MAL language to extend (D-042)"
    ),
) -> None:
    files = [(p.name, p.read_bytes()) for p in attach]
    copilots = _copilots(llm)
    prompt = prompt_file.read_text(encoding="utf-8")
    if base_language and run_id is None:
        run_id = copilots.dsl.create_run(prompt, files, base_language_url=base_language)
    _print(copilots.dsl.generate(prompt, files, run_id))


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
    run_id: str,
    stage: StageId = typer.Option(...),
    reason: str = typer.Option(...),
    actor: str = "analyst",
    branch: bool = typer.Option(False, help="Reopen in a new branch run; this run stays unchanged."),
    name: str | None = typer.Option(None, help="Name of the branch run."),
) -> None:
    if branch:
        _print(pipeline_reopen(_copilots(), run_id, stage, actor, reason, branch=True, name=name).to_json())
        return
    c = _copilots()
    _print(protocol.reopen(c.repo, run_id, stage, actor, reason))


@gate_app.command("send-back")
def gate_send_back(
    run_id: str,
    actor: str = "analyst",
    component: list[str] = typer.Option([], help="Gap component ids to send (default: all)."),
    diagnostics: bool = typer.Option(True, help="Also send the validator errors of stage 2."),
    note: str | None = None,
    branch: bool = typer.Option(False, help="Reopen gate 1 in a new branch run; this run stays unchanged."),
    name: str | None = None,
    apply: bool = typer.Option(True, help="Let the stage-1 copilot extend the language right away."),
    llm: str | None = None,
) -> None:
    """Send the gaps of the instance model back to gate 1 (D-040)."""
    c = _copilots(llm)
    result = send_back_gaps(c, run_id, actor, component or None, diagnostics, note, branch=branch, name=name)
    _print(result.to_json())
    if apply:
        _print(c.dsl.apply_change_request(result.run_id, actor, result.change_request_artifact_id))


@app.command("export-handoff")
def export_handoff(run_id: str, stage: StageId = typer.Option(...), out: Path = typer.Option(...)) -> None:
    """Write the hand-over package of an approved stage (artifacts, digest, decisions, glossary)."""
    out.mkdir(parents=True, exist_ok=True)
    for name, data in handoff_package(_copilots(), run_id, stage).items():
        (out / name).write_bytes(data)
    typer.echo(f"hand-over package written to {out}")


# ---- mal-toolbox (WP4b) ----------------------------------------------------------------------


def _toolbox_check(language: Path, model: Path) -> tuple[ValidationResult | None, ToolboxReport]:
    return analyse_files(language.read_bytes(), language.name, model.read_bytes())


def _print_diagnostics(report: ToolboxReport) -> None:
    for d in report.diagnostics:
        typer.echo(f"{d.severity.value:7} {d.code:28} {d.location or '-':24} {d.message}")
    typer.echo("model is valid" if report.passed else "model is NOT valid")


@toolbox_app.command("validate")
def toolbox_validate(language: Path, model: Path, as_json: bool = typer.Option(False, "--json")) -> None:
    """Validate a mal-toolbox model file (JSON/YAML) against a language (.mal/.mar/.json/.yml)."""
    result, report = _toolbox_check(language, model)
    if as_json:
        _print(result if result is not None else report)
    else:
        _print_diagnostics(report)
    if not report.passed:
        raise typer.Exit(code=1)


def _defense_flags(values: list[str]) -> dict[str, bool]:
    flags = {}
    for value in values:
        name, _, state = value.rpartition("=")
        if not name or state not in ("on", "off"):
            raise typer.BadParameter(f"'{value}' is not of the form ASSET:DEFENSE=on|off")
        flags[name] = state == "on"
    return flags


@toolbox_app.command("analyze")
def toolbox_analyze(
    language: Path,
    model: Path,
    entry: list[str] = typer.Option(
        [], "--entry", help="Entry point ASSET:STEP (default: @entrypoint tags)."
    ),
    target: list[str] = typer.Option([], "--target", help="Target ASSET:STEP."),
    defense: list[str] = typer.Option([], "--defense", help="Defense state ASSET:DEFENSE=on|off."),
    cut: list[str] = typer.Option([], "--cut", help="What-if: remove association ASSET.FIELD=OTHER."),
    config: Path | None = typer.Option(None, help="Take entry points, targets, variants from a sim config."),
    out: Path | None = typer.Option(None, help="Directory for toolbox_analysis.json/.md."),
) -> None:
    """Validate, then analyse reachability, defenses and what-if cuts (no LLM involved)."""
    settings = get_settings()
    sim_config = SimulationConfig.model_validate_json(config.read_bytes()) if config else None
    request = analysis_request(settings, sim_config)
    request.entry_points += entry
    request.targets += target
    request.defense_overrides.update(_defense_flags(defense))
    request.cuts += [AssociationCut.parse(c) for c in cut]
    _, report = analyse_files(language.read_bytes(), language.name, model.read_bytes(), request)
    if report.analysis is None:
        _print_diagnostics(report)
        raise typer.Exit(code=1)
    if out:
        out.mkdir(parents=True, exist_ok=True)
        (out / "toolbox_analysis.json").write_text(report.analysis.model_dump_json(indent=2) + "\n", "utf-8")
        (out / "toolbox_analysis.md").write_text(report.analysis.to_markdown(), "utf-8")
    typer.echo(report.analysis.to_markdown())


@toolbox_app.command("paths")
def toolbox_paths(
    language: Path,
    model: Path,
    source: str,
    target: str,
    max_hops: int | None = None,
    max_paths: int | None = None,
) -> None:
    """Graph paths SOURCE -> TARGET (pattern finder).

    Steps an attacker starting at SOURCE alone cannot reach under MAL semantics are marked.
    """
    settings = get_settings()
    lg, diagnostics = load_language(language.read_bytes(), language.name)
    check = None
    if lg is not None:
        data, diagnostics = parse_model(model.read_bytes())
        check = ToolboxModelChecker(lg).check(data) if data is not None else None
    if check is None or check.attack_graph is None:
        _print_diagnostics(
            ToolboxReport(passed=False, diagnostics=check.diagnostics if check else diagnostics)
        )
        raise typer.Exit(code=1)
    graph = StepGraph.from_attack_graph(check.attack_graph)
    try:
        reached = reach(graph, [source], graph.enabled_defenses()).depth
        paths = find_paths(
            check.attack_graph,
            source,
            target,
            settings.analysis_max_path_hops if max_hops is None else max_hops,
            settings.analysis_max_paths if max_paths is None else max_paths,
            reached,
        )
    except (ValueError, LookupError) as exc:
        typer.echo(str(exc).strip("'\""))
        raise typer.Exit(code=1) from exc
    for path in paths:
        marks = [f"{s} [unreachable]" if s in path.unreachable_steps else s for s in path.steps]
        typer.echo(f"{path.hops:2} hops: " + " -> ".join(marks))
    if not paths:
        typer.echo("no path within the hop limit")


@toolbox_app.command("run")
def toolbox_run(run_id: str, out: Path | None = None) -> None:
    """Analyse the latest instance model of a run (entry points/targets from its sim config)."""
    report = analyse_run(_copilots(), run_id)
    if report is None:
        typer.echo("the run has no language and instance model yet")
        raise typer.Exit(code=1)
    if report.analysis is None:
        _print_diagnostics(report)
        raise typer.Exit(code=1)
    if out:
        out.write_text(report.analysis.to_markdown(), encoding="utf-8")
    typer.echo(report.analysis.to_markdown())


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
