"""``mal-copilot eval ...`` (WP7 FR-37).

API keys come from the server settings / environment, never from command-line options. ``--fake`` replaces
every generator provider by ``fake`` and the judges by ``fake-a/b/c`` (offline demo and tests).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import typer

from mal_copilot.config import get_settings
from mal_copilot.evaluation.models import Budget
from mal_copilot.evaluation.service import EvaluationService
from mal_copilot.pipeline import build_storage

eval_app = typer.Typer(
    help="Evaluation: use cases A-SYN, A-ROLE, A-SEM, A-CAL, B-ADH, B-OVR, B-DOC, B-DOC-OVR; tables (WP7).",
    no_args_is_help=True,
)


def _service(llm: str | None = None) -> EvaluationService:
    settings = get_settings()
    if llm:
        settings = settings.model_copy(update={"llm_provider": llm})
    repo, blobs = build_storage(settings)
    return EvaluationService(settings, repo, blobs)


def _echo(obj: Any) -> None:
    typer.echo(json.dumps(obj, indent=2, default=str))


FAKE_JUDGES = ["fake-a", "fake-b", "fake-c"]


def _ensure(
    s: EvaluationService, experiment: str, template: str | None, overrides: str | None, fake: bool = False
) -> None:
    """Create ``experiment`` from its template (default: same ID) if it does not exist yet."""
    if s.engine.store.get(experiment) is None:
        data: dict[str, Any] = json.loads(overrides) if overrides else {}
        if fake:
            spec = s.engine.template(template or experiment)
            data["factors"] = {"provider": ["fake"]} | data.get("factors", {})
            data.setdefault("judges", FAKE_JUDGES[: len(spec.judges)])
        s.create(template or experiment, data or None, experiment)
        typer.echo(f"created experiment {experiment} from template {template or experiment}", err=True)
    elif overrides:
        raise typer.BadParameter(f"experiment {experiment} exists; overrides apply only when it is created")


TEMPLATE = typer.Option(
    None, "--template", help="template ID when the experiment is created (default: its ID)"
)
OVERRIDES = typer.Option(None, "--overrides", help="JSON overrides, e.g. '{\"repetitions\": 1}'")
LLM = typer.Option(None, "--llm", help="main generator provider (factor level 'main')")
FAKE = typer.Option(False, "--fake", help="offline: fake generators and fake judges (when created)")


@eval_app.command("list")
def eval_list(llm: str | None = LLM) -> None:
    """Templates, cases and stored experiments."""
    s = _service(llm)
    _echo(
        {
            "templates": [
                {"id": t["id"], "title": t["title"], "generation": t["generation"]} for t in s.templates()
            ],
            "cases": [{"id": c["id"], "kind": c["kind"], "title": c["title"]} for c in s.cases()],
            "experiments": [
                {"id": e["id"], "status": e["status"], "units": e["units"]} for e in s.experiments()
            ],
        }
    )


@eval_app.command("dry-run")
def eval_dry_run(
    experiment: str,
    pilot: bool = typer.Option(False, "--pilot"),
    template: str | None = TEMPLATE,
    overrides: str | None = OVERRIDES,
    llm: str | None = LLM,
    fake: bool = FAKE,
) -> None:
    """Runs, LLM calls, tokens and cost per provider (FR-14)."""
    s = _service("fake" if fake else llm)
    _ensure(s, experiment, template, overrides, fake)
    _echo(s.dry_run(experiment, pilot))


@eval_app.command("run")
def eval_run(
    experiment: str,
    pilot: bool = typer.Option(False, "--pilot", help="one case, one repetition, all conditions and judges"),
    budget_tokens: int | None = typer.Option(None, "--budget-tokens"),
    budget_currency: float | None = typer.Option(None, "--budget-currency", help="needs MALC_EVAL_PRICES"),
    template: str | None = TEMPLATE,
    overrides: str | None = OVERRIDES,
    llm: str | None = LLM,
    fake: bool = FAKE,
) -> None:
    """Run the units and the scorers (idempotent: finished units are skipped)."""
    s = _service("fake" if fake else llm)
    _ensure(s, experiment, template, overrides, fake)
    budget = None
    if budget_tokens is not None or budget_currency is not None:
        budget = Budget(tokens=budget_tokens, currency=budget_currency)
    status = s.start(experiment, pilot=pilot, budget=budget, background=False)
    _echo(
        {
            k: status[k]
            for k in (
                "id",
                "status",
                "message",
                "units",
                "pilot_units",
                "tokens_used",
                "judge_tokens_used",
                "cost_used",
            )
        }
    )


@eval_app.command("score")
def eval_score(
    experiment: str,
    judges: list[str] | None = typer.Option(None, "--judges", help="judge IDs (default: the experiment's)"),
    force: bool = typer.Option(False, "--force", help="score again even if a record exists"),
    offline: bool = typer.Option(False, "--offline", help="only stored judge answers (no calls)"),
    scorers: list[str] | None = typer.Option(None, "--scorer", help="only these scorers (default: all)"),
) -> None:
    _echo(_service().score(experiment, judges or None, None, force, offline, scorers or None))


@eval_app.command("table")
def eval_table(
    experiment: str,
    table: str = typer.Option(..., "--table", help="A, B, C, P or D"),
    fmt: str = typer.Option("md", "--format", help="csv, md or tex"),
    rescored: str | None = typer.Option(None, "--rescored", help="experiment with the re-scored ER outputs"),
    also: list[str] | None = typer.Option(None, "--also", help="companion experiment (A-ROLE, B-ADH)"),
    out: Path | None = typer.Option(None, "--out"),
) -> None:
    if table not in ("A", "B", "C", "P", "D") or fmt not in ("csv", "md", "tex"):
        raise typer.BadParameter("--table A|B|C|P|D, --format csv|md|tex")
    text = _service().table(experiment, table, fmt, rescored, False, also or None)  # type: ignore[arg-type]
    if out:
        out.write_text(text, encoding="utf-8")
        typer.echo(f"wrote {out}")
    else:
        typer.echo(text, nl=False)


@eval_app.command("export")
def eval_export(experiment: str, out: Path | None = typer.Option(None, "--out")) -> None:
    """Zip with manifest, LCO exports, recordings, score records and CSVs (FR-28)."""
    path = out or Path(f"{experiment}.zip")
    path.write_bytes(_service().export(experiment))
    typer.echo(f"wrote {path}")


@eval_app.command("delete")
def eval_delete(
    experiment: str, yes: bool = typer.Option(False, "--yes", help="delete without asking")
) -> None:
    """Delete an experiment with all its runs, recordings and scores (D-077). Cannot be undone."""
    if not yes:
        typer.confirm(f"Delete experiment {experiment} with all its runs and scores?", abort=True)
    _echo(_service().delete(experiment))


@eval_app.command("suite")
def eval_suite(
    templates: list[str] | None = typer.Argument(None, help="use cases (default: all six, protocol order)"),
    pilot: bool = typer.Option(False, "--pilot", help="only the pilot of every use case"),
    fake: bool = FAKE,
) -> None:
    """Run the paper's evaluation: every use case in protocol order, finished ones skipped (D-080)."""
    s = _service("fake" if fake else None)
    _echo(s.suite_start(templates or None, pilot=pilot, fake=fake, background=False))
