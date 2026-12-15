"""Run endpoints: create, list, import/export, LCO view, context, ledger, prompts, hand-over packages.

Installed by :func:`mal_copilot.api.app.create_app`; ``C`` gives the copilots of the server configuration,
``L`` those of the request's LLM selection (X-LLM-* headers, D-029).
"""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import PlainTextResponse, Response
from starlette.concurrency import run_in_threadpool

from mal_copilot.api import project_routes
from mal_copilot.api.bodies import (
    BaseLanguageBody,
    ReferenceRunBody,
)
from mal_copilot.errors import (
    RunNotFound,
)
from mal_copilot.lco.assembler import assemble
from mal_copilot.lco.export import export_run, import_run
from mal_copilot.lco.models import StageId
from mal_copilot.lco.timing import gate_timings, gate_timings_csv
from mal_copilot.llm.call_record import read_record
from mal_copilot.pipeline import (
    Copilots,
    handoff_package,
    ledger_csv,
)
from mal_copilot.prompt_catalog import prompt_catalog
from mal_copilot.stages.stage1_dsl.base_language import preview_base_language


def _attachments(c: Copilots, run_id: str) -> list[tuple[str, bytes]]:
    intent = c.repo.get_run(run_id).user_intent
    return [(a.filename, c.blobs.get(a.blob_uri, a.sha256)) for a in intent.attachments]


def install(app: FastAPI, C: Any, L: Any) -> None:  # noqa: N803 - the dependency names of the handlers
    # ---- runs --------------------------------------------------------------------------------

    @app.post("/v1/runs")
    async def create_run(
        prompt: str = Form(...),
        name: str | None = Form(default=None),
        base_language_url: str | None = Form(
            default=None, description="GitHub link of an existing MAL language used as the base (D-042)"
        ),
        files: list[UploadFile] = File(default=[]),
        project_id: str | None = Form(default=None, description="project the run belongs to (D-049)"),
        c: Copilots = C,
    ) -> dict[str, str]:
        project_id = (project_id or "").strip() or None
        if project_id:
            project_routes.projects_for(c).get(project_id)  # 404 before any upload is stored
        uploads = [(f.filename or "upload", await f.read()) for f in files]
        run_id = await run_in_threadpool(  # the base-language import fetches from GitHub
            c.dsl.create_run,
            prompt,
            uploads,
            name=(name or "").strip() or None,
            base_language_url=(base_language_url or "").strip() or None,
            project_id=project_id,
        )
        return {"run_id": run_id}

    @app.post("/v1/base-languages/preview")
    def base_language_preview(body: BaseLanguageBody, c: Copilots = C) -> dict[str, Any]:
        """Fetch and compile a base language without creating a run (check a link in the UI)."""
        return preview_base_language(body.url, c.dsl.settings)

    @app.get("/v1/runs")
    def list_runs(
        project: str | None = Query(default=None, description="project id, or 'none' for runs without one"),
        limit: int | None = Query(default=None, ge=1),
        c: Copilots = C,
    ) -> list[dict[str, Any]]:
        project_id = None if project is None else ("" if project == "none" else project)
        default = 200 if project_id is None else None
        runs = c.repo.list_runs(limit=limit or default, project_id=project_id)
        return [s.model_dump(mode="json") for s in runs]

    @app.post("/v1/runs/import")
    async def runs_import(
        file: UploadFile = File(...), project_id: str | None = Form(default=None), c: Copilots = C
    ) -> dict[str, str]:
        try:
            data = json.loads(await file.read())
        except json.JSONDecodeError as exc:
            raise HTTPException(422, f"not a JSON export: {exc}") from exc
        projects = project_routes.projects_for(c)
        project_id = (project_id or "").strip() or None
        if project_id:
            projects.get(project_id)

        def store() -> str:  # blob and run-document writes to the bucket: off the event loop (D-077)
            run_id = import_run(c.repo, c.blobs, data)
            imported = c.repo.get_run(run_id).project_id
            if project_id or (imported and not projects.exists(imported)):
                c.repo.set_project(run_id, project_id)  # the project of another installation is unknown here
            return run_id

        return {"run_id": await run_in_threadpool(store)}

    @app.delete("/v1/runs/{run_id}", status_code=204)
    def delete_run(run_id: str, c: Copilots = C) -> None:
        """Delete a run with its artifacts (D-063). Branches stay; evaluation runs are refused (409)."""
        c.repo.delete_run(run_id, c.blobs)

    @app.get("/v1/runs/{run_id}")
    def get_run(run_id: str, c: Copilots = C) -> dict[str, Any]:
        return c.repo.get_run(run_id).model_dump(mode="json")

    @app.get("/v1/runs/{run_id}/artifacts/{artifact_id}/content")
    def artifact_content(run_id: str, artifact_id: str, c: Copilots = C) -> Response:
        artifact = c.repo.get_run(run_id).artifact(artifact_id)
        if artifact is None:
            raise HTTPException(404, f"unknown artifact {artifact_id}")
        return Response(c.blobs.get(artifact.blob_uri, artifact.sha256), media_type=artifact.media_type)

    @app.get("/v1/runs/{run_id}/context")
    def get_context_sections(
        run_id: str,
        stage: StageId,
        task: str = "",
        focus: list[str] = Query(default=[]),
        c: Copilots = C,
    ) -> dict[str, Any]:
        context = assemble(
            c.repo.get_run(run_id),
            c.blobs,
            stage,
            task,
            focus_elements=set(focus) or None,
            tokens_per_char=c.settings.tokens_per_char,
        )
        return {**context.model_dump(mode="json"), "total_est_tokens": context.total_est_tokens()}

    @app.get("/v1/runs/{run_id}/context/{stage}", response_class=PlainTextResponse)
    def get_context(run_id: str, stage: StageId, task: str = "", c: Copilots = C) -> str:
        return assemble(c.repo.get_run(run_id), c.blobs, stage, task).render()

    @app.get("/v1/runs/{run_id}/ledger/{index}/call")
    def get_ledger_call(run_id: str, index: int, c: Copilots = C) -> dict[str, Any]:
        ledger = c.repo.get_run(run_id).token_ledger
        if not 0 <= index < len(ledger):
            raise RunNotFound(f"run {run_id} has no ledger entry {index}")
        entry = ledger[index]
        if not entry.call_blob_uri or not entry.call_sha256:
            raise RunNotFound(
                f"ledger entry {index} of run {run_id} has no stored prompt (recorded before D-050 or "
                "with MALC_RECORD_PROMPTS=false)",
                "NO_CALL_RECORD",
            )
        return read_record(c.blobs, entry.call_blob_uri, entry.call_sha256).model_dump(mode="json")

    @app.post("/v1/eval/cases/{case_id}/open-as-run", status_code=201)
    def open_case_reference(case_id: str, body: ReferenceRunBody, c: Copilots = L) -> dict[str, Any]:
        """The reference model of a lifecycle case as an ordinary run (D-050)."""
        from mal_copilot.evaluation.cases import CaseRegistry
        from mal_copilot.evaluation.reference_run import REFERENCE_PROJECT, open_reference_run

        registry = CaseRegistry(c.settings.evaluation_dir() / "cases")
        if case_id not in registry.ids():
            raise RunNotFound(f"unknown case {case_id!r}", "UNKNOWN_CASE")
        projects = project_routes.projects_for(c)
        if body.project_id:
            projects.get(body.project_id)  # 404 for an unknown project
            project_id = body.project_id
        else:
            project_id = projects.ensure(
                REFERENCE_PROJECT,
                "Reference models",
                "Reference models of the evaluation cases, opened as runs (validated, approved on opening).",
                "user",
            ).project_id
        ref = open_reference_run(c, registry.get(case_id), body.actor, project_id)
        return {"run_id": ref.run_id, "project_id": ref.project_id}

    @app.get("/v1/prompts")
    def get_prompts(c: Copilots = C) -> dict[str, Any]:
        return prompt_catalog(c.settings)

    @app.get("/v1/runs/{run_id}/ledger", response_model=None)
    def get_ledger(run_id: str, format: str = "json", c: Copilots = C) -> Any:
        if format == "csv":
            return PlainTextResponse(
                ledger_csv(c.repo, run_id),
                media_type="text/csv",
                headers={"Content-Disposition": f'attachment; filename="ledger-{run_id}.csv"'},
            )
        return [e.model_dump(mode="json") for e in c.repo.get_run(run_id).token_ledger]

    @app.get("/v1/runs/{run_id}/gate-times", response_model=None)
    def get_gate_times(run_id: str, format: str = "json", c: Copilots = C) -> Any:
        lco = c.repo.get_run(run_id)
        if format == "csv":
            return PlainTextResponse(
                gate_timings_csv(lco),
                media_type="text/csv",
                headers={"Content-Disposition": f'attachment; filename="gate-times-{run_id}.csv"'},
            )
        return [t.model_dump(mode="json") for t in gate_timings(lco)]

    @app.get("/v1/runs/{run_id}/export")
    def get_export(run_id: str, with_blobs: bool = True, c: Copilots = C) -> dict[str, Any]:
        return export_run(c.repo, c.blobs, run_id, with_blobs)

    @app.get("/v1/runs/{run_id}/handoff/{stage}")
    def get_handoff(run_id: str, stage: StageId, c: Copilots = C) -> Response:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in sorted(handoff_package(c, run_id, stage).items()):
                archive.writestr(name, data)
        filename = f"handoff-{stage.value}-{run_id[:8]}.zip"
        return Response(
            buffer.getvalue(),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
