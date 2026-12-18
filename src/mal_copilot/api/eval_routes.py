"""Evaluation endpoints under ``/v1/eval`` (WP7 FR-36).

Generator and judge keys are per-request headers ``X-Eval-Key-Gemini`` / ``-Anthropic`` / ``-Openai``
(FR-35); they are used for that start or scoring call only and never stored. Errors are
``{code, message, details}`` like every other endpoint.
"""

from __future__ import annotations

import weakref
from collections.abc import Iterator
from typing import Any, Literal

from fastapi import Depends, FastAPI, Query, Request
from fastapi.responses import PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from mal_copilot.evaluation.experiments import ExperimentNotFound
from mal_copilot.evaluation.models import Budget
from mal_copilot.evaluation.service import EvaluationService, keys_from_headers
from mal_copilot.pipeline import Copilots

EXPORT_CHUNK = 1024 * 1024

_SERVICES: weakref.WeakKeyDictionary[Any, EvaluationService] = weakref.WeakKeyDictionary()
MEDIA = {"csv": "text/csv", "md": "text/markdown", "tex": "application/x-tex"}


class CreateBody(BaseModel):
    template: str
    experiment_id: str | None = None
    overrides: dict[str, Any] = Field(default_factory=dict)
    project_id: str | None = None


class StartBody(BaseModel):
    pilot: bool = False
    budget: Budget | None = None


class SuiteBody(BaseModel):
    #: templates to run (default: all six use cases); always run in the order of the protocol (D-080)
    templates: list[str] | None = None
    pilot: bool = False
    #: offline: experiments created by the suite use fake generators and fake judges
    fake: bool = False
    project_id: str | None = None


class DryRunBody(BaseModel):
    pilot: bool = False


class ScoreBody(BaseModel):
    judges: list[str] | None = None
    #: only these scorers (default: the experiment's); e.g. legacy_defects on an older run (D-079)
    scorers: list[str] | None = None
    force: bool = False
    offline: bool = False


def service_for(c: Copilots) -> EvaluationService:
    """One service (and engine with its worker threads) per repository."""
    svc = _SERVICES.get(c.repo)
    if svc is None:
        from mal_copilot.api.project_routes import kv_for
        from mal_copilot.evaluation.store import EvalStore

        svc = EvaluationService(c.settings, c.repo, c.blobs, EvalStore(kv_for(c)))
        _SERVICES[c.repo] = svc
    elif svc.engine.settings != c.settings:  # settings changed in the running tool (D-074)
        svc.engine.settings = c.settings
    return svc


def install(app: FastAPI, copilots_dependency: Any) -> None:
    C = Depends(copilots_dependency)

    def svc(c: Copilots = C) -> EvaluationService:
        return service_for(c)

    S = Depends(svc)

    @app.get("/v1/eval/cases")
    def eval_cases(s: EvaluationService = S) -> list[dict[str, Any]]:
        return s.cases()

    @app.get("/v1/eval/cases/{case_id}")
    def eval_case(case_id: str, s: EvaluationService = S) -> dict[str, Any]:
        _known_case(s, case_id)
        return s.case(case_id)

    @app.get("/v1/eval/cases/{case_id}/files/{name}", response_class=PlainTextResponse)
    def eval_case_file(case_id: str, name: str, s: EvaluationService = S) -> str:
        _known_case(s, case_id)
        try:
            return s.case_file(case_id, name)
        except KeyError as exc:
            raise ExperimentNotFound(f"case {case_id} has no file {name!r}", "UNKNOWN_FILE") from exc

    @app.get("/v1/eval/cases/{case_id}/download")
    def eval_case_zip(case_id: str, s: EvaluationService = S) -> Response:
        _known_case(s, case_id)
        filename, data = s.case_download(case_id)
        return _attachment(filename, data)

    @app.get("/v1/eval/cases/{case_id}/download/{name}")
    def eval_case_download(case_id: str, name: str, s: EvaluationService = S) -> Response:
        _known_case(s, case_id)
        try:
            filename, data = s.case_download(case_id, name)
        except KeyError as exc:
            raise ExperimentNotFound(f"case {case_id} has no file {name!r}", "UNKNOWN_FILE") from exc
        return _attachment(filename, data)

    @app.get("/v1/eval/templates")
    def eval_templates(s: EvaluationService = S) -> list[dict[str, Any]]:
        return s.templates()

    @app.get("/v1/eval/providers")
    def eval_providers(request: Request, s: EvaluationService = S) -> dict[str, bool]:
        return s.providers(keys_from_headers(request.headers))

    @app.get("/v1/eval/suite")
    def eval_suite(s: EvaluationService = S) -> dict[str, Any]:
        """State of the paper's evaluation run (D-080)."""
        return s.suite_status()

    @app.post("/v1/eval/suite/start", status_code=202)
    def eval_suite_start(
        request: Request, body: SuiteBody | None = None, s: EvaluationService = S
    ) -> dict[str, Any]:
        """Run every use case of the paper in protocol order; finished experiments are skipped (D-080)."""
        body = body or SuiteBody()
        keys = keys_from_headers(request.headers)
        background = not s.settings.eval_synchronous
        return s.suite_start(body.templates, body.pilot, body.fake, body.project_id, keys, background)

    @app.post("/v1/eval/suite/stop")
    def eval_suite_stop(s: EvaluationService = S) -> dict[str, Any]:
        """Pause the current experiment and stop the suite; finished units and scores stay."""
        return s.suite_stop()

    @app.get("/v1/eval/experiments")
    def eval_experiments(
        project: str | None = Query(None, description="only experiments whose runs go to this project"),
        s: EvaluationService = S,
    ) -> list[dict[str, Any]]:
        return s.experiments(project)

    @app.post("/v1/eval/experiments", status_code=201)
    def eval_create(body: CreateBody, s: EvaluationService = S) -> dict[str, Any]:
        return s.create(body.template, body.overrides, body.experiment_id, body.project_id)

    @app.get("/v1/eval/experiments/{experiment_id}/log")
    def eval_log(experiment_id: str, s: EvaluationService = S) -> Response:
        text = s.log_text(experiment_id)
        headers = {"Content-Disposition": f'attachment; filename="log_{experiment_id}.tsv"'}
        return Response(text, media_type="text/tab-separated-values; charset=utf-8", headers=headers)

    @app.post("/v1/eval/experiments/{experiment_id}/dry-run")
    def eval_dry_run(
        experiment_id: str, body: DryRunBody | None = None, s: EvaluationService = S
    ) -> dict[str, Any]:
        return s.dry_run(experiment_id, pilot=bool(body and body.pilot))

    @app.post("/v1/eval/experiments/{experiment_id}/start", status_code=202)
    def eval_start(
        experiment_id: str, request: Request, body: StartBody | None = None, s: EvaluationService = S
    ) -> dict[str, Any]:
        body = body or StartBody()
        keys = keys_from_headers(request.headers)
        background = not s.settings.eval_synchronous
        return s.start(experiment_id, pilot=body.pilot, budget=body.budget, keys=keys, background=background)

    @app.post("/v1/eval/experiments/{experiment_id}/pause")
    def eval_pause(experiment_id: str, s: EvaluationService = S) -> dict[str, Any]:
        return s.pause(experiment_id)

    @app.post("/v1/eval/experiments/{experiment_id}/cancel")
    def eval_cancel(experiment_id: str, s: EvaluationService = S) -> dict[str, Any]:
        return s.cancel(experiment_id)

    @app.delete("/v1/eval/experiments/{experiment_id}")
    def eval_delete(experiment_id: str, s: EvaluationService = S) -> dict[str, Any]:
        """Delete an experiment with all its runs and scores (D-077); 409 while running or still used."""
        return s.delete(experiment_id)

    @app.get("/v1/eval/experiments/{experiment_id}/status")
    def eval_status(experiment_id: str, s: EvaluationService = S) -> dict[str, Any]:
        return s.status(experiment_id)

    @app.post("/v1/eval/experiments/{experiment_id}/score")
    def eval_score(
        experiment_id: str, request: Request, body: ScoreBody | None = None, s: EvaluationService = S
    ) -> dict[str, Any]:
        body = body or ScoreBody()
        keys = keys_from_headers(request.headers)
        return s.score(experiment_id, body.judges, keys, body.force, body.offline, body.scorers)

    @app.get("/v1/eval/experiments/{experiment_id}/results", response_model=None)
    def eval_results(
        experiment_id: str,
        table: Literal["A", "B", "C", "P", "D"] | None = None,
        format: Literal["json", "csv", "md", "tex"] = "json",
        rescored: str | None = Query(
            None, description="experiment with the re-scored ER 2025 outputs (A-CAL)"
        ),
        also: str | None = Query(
            None, description="comma-separated companion experiments (A-ROLE for table A, B-ADH for table D)"
        ),
        pilot: bool = Query(False, description="show the pilot units instead of the main units"),
        s: EvaluationService = S,
    ) -> Any:
        if table is None:
            return {"records": s.records(experiment_id)}
        companions = [x.strip() for x in (also or "").split(",") if x.strip()]
        if format == "json":
            return s.table(experiment_id, table, None, rescored, pilot, companions)
        text = s.table(experiment_id, table, format, rescored, pilot, companions)
        return Response(text, media_type=f"{MEDIA[format]}; charset=utf-8")

    @app.get("/v1/eval/experiments/{experiment_id}/judges")
    def eval_judges(experiment_id: str, s: EvaluationService = S) -> dict[str, Any]:
        return s.judges(experiment_id)

    @app.get("/v1/eval/experiments/{experiment_id}/judge-calls")
    def eval_judge_calls(experiment_id: str, s: EvaluationService = S) -> list[dict[str, Any]]:
        s.engine.get(experiment_id)
        return s.judge_calls(experiment_id)

    @app.get("/v1/eval/experiments/{experiment_id}/judge-calls/{sha256}")
    def eval_judge_call(experiment_id: str, sha256: str, s: EvaluationService = S) -> dict[str, Any]:
        s.engine.get(experiment_id)
        try:
            return s.judge_call(experiment_id, sha256)
        except KeyError as exc:
            raise ExperimentNotFound(
                f"no judge call {sha256[:12]} in {experiment_id}", "UNKNOWN_CALL"
            ) from exc

    @app.get("/v1/eval/experiments/{experiment_id}/export")
    def eval_export(experiment_id: str, s: EvaluationService = S) -> StreamingResponse:
        # Streamed in chunks without Content-Length (D-083): Cloud Run rejects a buffered HTTP/1 response
        # above 32 MiB, which the browser shows as "site wasn't available" for large lifecycle experiments.
        out = s.export_file(experiment_id)

        def chunks() -> Iterator[bytes]:
            try:
                while block := out.read(EXPORT_CHUNK):
                    yield block
            finally:
                out.close()

        headers = {"Content-Disposition": f'attachment; filename="{experiment_id}.zip"'}
        return StreamingResponse(chunks(), media_type="application/zip", headers=headers)


def _attachment(filename: str, data: bytes) -> Response:
    suffix = filename.rsplit(".", 1)[-1]
    media = {"zip": "application/zip", "json": "application/json", "md": "text/markdown"}.get(
        suffix, "text/plain; charset=utf-8"
    )
    return Response(
        data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


def _known_case(s: EvaluationService, case_id: str) -> None:
    if case_id not in s.engine.cases.ids():
        raise ExperimentNotFound(f"unknown case {case_id!r}", "UNKNOWN_CASE")
