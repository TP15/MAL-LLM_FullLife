"""HTTP API (FastAPI), deployed as a Google Cloud Run service together with the web UI.

Endpoints (synchronous, D-012; handlers stay thin so they can move behind a queue later)::

    GET  /health
    GET|POST|DELETE /v1/session                    access-code session of a public deployment (D-033)
    GET  /v1/llm/models                            selectable providers and models (UI settings)
    POST /v1/llm/check                             test the key/model given in the X-LLM-* headers
    POST /v1/runs                                  create a run (user intent + files, optional name,
                                                   optional base_language_url: GitHub link, D-042)
    POST /v1/base-languages/preview                fetch + compile a base language without a run
    GET  /v1/runs                                  list runs
    POST /v1/runs/import                           import an exported run
    GET  /v1/runs/{run_id}                         LCO view (without blob contents)
    GET  /v1/runs/{run_id}/artifacts/{id}/content  content of one artifact version
    GET  /v1/runs/{run_id}/context?stage=&task=    assembled context as sections (tier, tokens)
    GET  /v1/runs/{run_id}/context/{stage}         assembled context as text (debugging, evaluation)
    GET  /v1/runs/{run_id}/ledger[?format=csv]     token ledger
    GET  /v1/runs/{run_id}/gate-times[?format=csv] time from "ready for gate" to each gate decision
    GET  /v1/runs/{run_id}/ledger/{index}/call     one model call as sent and answered (D-050)
    GET  /v1/prompts                               catalogue of all system prompts and templates
    GET  /v1/runs/{run_id}/export                  complete run export (LCO + blobs)
    GET  /v1/runs/{run_id}/handoff/{stage}         hand-over package of a stage (zip)
    POST /v1/runs/{run_id}/dsl/generate | refine | edit | apply-change-request
    POST /v1/runs/{run_id}/instance/generate | refine | edit
    GET  /v1/runs/{run_id}/instance
    GET  /v1/runs/{run_id}/instance/send-back      preview: gaps + errors that would go to gate 1
    POST /v1/runs/{run_id}/instance/send-back      send them to gate 1, in place or as a branch run
    POST /v1/runs/{run_id}/branches                reopen a stage in a branch run (run unchanged)
    GET  /v1/runs/{run_id}/instance/analysis       mal-toolbox analysis of the current instance model
    POST /v1/runs/{run_id}/simulation/generate (= configure) | refine | edit | run | report
    GET  /v1/runs/{run_id}/simulation/status | metrics
    GET  /v1/runs/{run_id}/simulation/report       rendered Markdown of the validated report
    GET  /v1/runs/{run_id}/gates/{stage}           gate checklist (crossing conditions)
    POST /v1/runs/{run_id}/gates/{stage}/approve | override | reopen | regenerate-digest
    POST /v1/toolbox/validate                      validate a mal-toolbox model file (language + model)
    POST /v1/toolbox/analyze                       validate + qualitative attack-graph analysis
    POST /generate-mal                             legacy MAL-LLM contract (form fields)
    GET  /*                                        the web UI (if ``MALC_FRONTEND_DIST`` is set)

Endpoints that may call an LLM accept the per-request selection headers ``X-LLM-Provider``,
``X-LLM-Model``, ``X-LLM-Light-Model`` and ``X-LLM-Api-Key`` (:mod:`.llm_access`, D-029).

Errors have the body ``{code, message, details}``. Domain errors are mapped to HTTP status codes:
invalid protocol transitions -> 409, unknown runs -> 404, schema/caps violations and rejected model
selections -> 422, LLM transport and provider problems -> 502.
"""

from __future__ import annotations

import io
import json
import logging
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from pydantic import AfterValidator, BaseModel, SecretStr, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from mal_copilot import __version__
from mal_copilot.analysis.report import AnalysisOptions, analyse_files
from mal_copilot.api import access, eval_routes, project_routes
from mal_copilot.api.llm_access import (
    LLMSelection,
    LLMSelectionRejected,
    catalogue,
    redact,
    selection_from_headers,
    settings_for,
)
from mal_copilot.config import get_settings
from mal_copilot.errors import (
    AnswerSourceMixed,
    CapExceeded,
    InvalidTransition,
    LLMOutputError,
    LLMTransportError,
    MalCopilotError,
    RunNotFound,
    StageFailed,
)
from mal_copilot.evaluation.experiments import ExperimentConflict, ExperimentError, ExperimentNotFound
from mal_copilot.lco import protocol
from mal_copilot.lco.assembler import assemble
from mal_copilot.lco.export import export_run, import_run
from mal_copilot.lco.models import ArtifactKind, StageId
from mal_copilot.lco.origin import EVAL_ACTOR, ApiOriginMiddleware
from mal_copilot.lco.timing import gate_timings, gate_timings_csv
from mal_copilot.llm.base import CallContext
from mal_copilot.llm.call_record import read_record
from mal_copilot.llm.factory import LLMNotConfigured
from mal_copilot.pipeline import (
    Copilots,
    analyse_run,
    build_copilots,
    handoff_package,
    ledger_csv,
    send_back_gaps,
    with_settings,
)
from mal_copilot.pipeline import reopen as pipeline_reopen
from mal_copilot.projects import ProjectConflict, ProjectError, ProjectNotFound
from mal_copilot.prompt_catalog import prompt_catalog
from mal_copilot.stages.common.images import ImageRejected
from mal_copilot.stages.stage1_dsl.base_language import BaseLanguageError, preview_base_language

log = logging.getLogger(__name__)

#: Exceptions of these packages come from an LLM provider SDK ...
VERTEX_AI_DISABLED = (
    "Gemini was called through Vertex AI (no API key was sent), but the Vertex AI API is not enabled "
    "in this Google Cloud project. Enter a Gemini API key in the settings and set "
    "MALC_GEMINI_USE_VERTEX=false on the service, or enable the Vertex AI API (D-036)."
)
PROVIDER_MODULES = ("google.genai", "anthropic", "openai", "httpx", "httpx2")
#: ... and of these from Google Cloud itself (Cloud Storage, Secret Manager, credentials).
CLOUD_MODULES = ("google.api_core", "google.cloud", "google.auth", "grpc")


def _from(exc: Exception, packages: tuple[str, ...]) -> bool:
    module = type(exc).__module__
    return any(module == p or module.startswith(p + ".") for p in packages)


@lru_cache
def get_copilots() -> Copilots:
    return build_copilots(get_settings())


def _human_actor(value: str) -> str:
    """Actor names from the API are never the evaluation engine's reserved name (D-062).

    An empty actor is left to the protocol, which answers ``ACTOR_REQUIRED`` where a human is needed.
    """
    if value.strip().lower() == EVAL_ACTOR:
        raise ValueError(f"'{EVAL_ACTOR}' is reserved for automatic approvals of the evaluation engine")
    return value


Actor = Annotated[str, AfterValidator(_human_actor)]


class PromptBody(BaseModel):
    prompt: str


class BaseLanguageBody(BaseModel):
    url: str


class InstructionBody(BaseModel):
    instruction: str
    actor: Actor = "user"


class EditBody(BaseModel):
    content: dict[str, Any]
    rationale: str | None = None
    actor: Actor = "user"


class ReferenceRunBody(BaseModel):
    actor: Actor
    project_id: str | None = None


class TextBody(BaseModel):
    text: str
    actor: Actor = "user"


class ApproveBody(BaseModel):
    actor: Actor
    comment: str | None = None


class OverrideBody(BaseModel):
    actor: Actor
    decision_ids: list[str]
    reason: str


class ReopenBody(BaseModel):
    actor: Actor
    reason: str


class BranchBody(BaseModel):
    stage: StageId
    actor: Actor
    reason: str
    name: str | None = None


class SendBackBody(BaseModel):
    actor: Actor
    components: list[str] | None = None  # gap components to send; None = all open gaps
    include_diagnostics: bool = True
    note: str | None = None
    branch: bool = False  # True: keep this run unchanged, reopen stage 1 in a branch run (D-041)
    name: str | None = None  # name of the branch run


class ChangeRequestBody(BaseModel):
    actor: Actor
    artifact_id: str | None = None  # default: the latest change request of stage 1


class CorrectionBody(BaseModel):
    actor: Actor
    text: str


class AnswerBody(BaseModel):
    actor: Actor
    resolution: str


_STATUS = {
    ProjectNotFound: 404,
    ProjectConflict: 409,
    ProjectError: 422,
    ExperimentNotFound: 404,
    ExperimentConflict: 409,
    ExperimentError: 422,
    InvalidTransition: 409,
    RunNotFound: 404,
    CapExceeded: 422,
    LLMOutputError: 422,
    StageFailed: 422,
    LLMSelectionRejected: 422,
    LLMNotConfigured: 422,
    LLMTransportError: 502,
    ImageRejected: 422,
    AnswerSourceMixed: 409,
    BaseLanguageError: 422,
}


def _error(status: int, code: str, message: str, details: Any = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code, "message": message, "details": details})


def _selection(request: Request) -> LLMSelection | None:
    return getattr(request.state, "llm_selection", None)


def create_app(copilots_dependency: Any = get_copilots) -> FastAPI:
    app = FastAPI(
        title="MAL Copilot",
        version=__version__,
        description="LLM copilots across the Meta Attack Language lifecycle.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_settings().cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.add_middleware(ApiOriginMiddleware)  # gate events of requests have origin "api" (D-062)

    # Access code of a public deployment (D-033); a no-op unless MALC_ACCESS_TOKEN is set.
    access.install(app, get_settings().access_token)

    # ---- errors: {code, message, details}; the request's API key never appears -------------

    @app.exception_handler(MalCopilotError)
    async def domain_error(request: Request, exc: MalCopilotError) -> JSONResponse:
        status = next((code for cls, code in _STATUS.items() if isinstance(exc, cls)), 400)
        details = None
        if isinstance(exc, CapExceeded):
            details = [d.model_dump(mode="json") for d in exc.diagnostics]
        message = redact(exc.message, _selection(request))
        if status >= 422:  # failures of a stage or the LLM: visible in the Cloud Run logs (redacted)
            log.warning("%s %s %s: %s", request.url.path, status, exc.code, message[:2000])
        return _error(status, exc.code, message, details)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "NOT_FOUND", 422: "UNPROCESSABLE", 405: "METHOD_NOT_ALLOWED"}.get(
            exc.status_code, "HTTP_ERROR"
        )
        return _error(exc.status_code, code, redact(str(exc.detail), _selection(request)))

    @app.exception_handler(RequestValidationError)
    async def request_invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        return _error(
            422,
            "INVALID_REQUEST",
            "the request is not valid",
            json.loads(json.dumps(exc.errors(), default=str)),
        )

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        message = redact(f"{type(exc).__name__}: {exc}", _selection(request))
        log.error("unhandled error: %s", message)  # redacted; no traceback with request data
        if _from(exc, CLOUD_MODULES):  # e.g. a missing bucket permission
            return _error(502, "GOOGLE_CLOUD_ERROR", message)
        if _from(exc, PROVIDER_MODULES):
            if "SERVICE_DISABLED" in message and "aiplatform.googleapis.com" in message:
                return _error(502, "VERTEX_AI_DISABLED", VERTEX_AI_DISABLED, message[:1000])
            return _error(502, "LLM_PROVIDER_ERROR", message)
        return _error(500, "INTERNAL_ERROR", message)

    C = Depends(copilots_dependency)

    def llm_copilots(request: Request, c: Copilots = C) -> Copilots:
        """Copilots for this request: the X-LLM-* headers select provider, models and key."""
        selection = selection_from_headers(request.headers)
        request.state.llm_selection = selection
        return c if selection is None else with_settings(c, settings_for(c.settings, selection))

    L = Depends(llm_copilots)

    eval_routes.install(app, copilots_dependency)  # WP7: /v1/eval/...
    project_routes.install(app, copilots_dependency)  # D-049: /v1/projects/...

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    # ---- LLM selection (UI settings) ---------------------------------------------------------

    @app.get("/v1/llm/models")
    def llm_models(c: Copilots = C) -> dict[str, Any]:
        return catalogue(c.settings)

    @app.post("/v1/llm/check")
    def llm_check(c: Copilots = L) -> dict[str, Any]:
        """A minimal call with the selected light model; tells the UI whether the key works."""
        provider, model = c.settings.llm_provider, c.settings.cheap_model()
        if provider == "fake":
            return {"ok": True, "provider": provider, "model": model, "message": "offline demo provider"}
        from mal_copilot.llm.factory import build_provider

        try:
            build_provider(c.settings).generate_text(
                system="Answer with the single word OK.",
                prompt="Reply OK.",
                ctx=CallContext(run_id=None, stage=None, purpose="key_check"),
                model=model,
            )
        except Exception as exc:  # report, never raise: the UI shows the reason next to the key
            key = getattr(c.settings, f"{provider}_api_key", None)
            text = f"{type(exc).__name__}: {exc}"
            if isinstance(key, SecretStr) and key.get_secret_value():
                text = text.replace(key.get_secret_value(), "***")
            return {"ok": False, "provider": provider, "model": model, "message": text[:500]}
        return {"ok": True, "provider": provider, "model": model, "message": "key and model work"}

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
        run_id = import_run(c.repo, c.blobs, data)
        imported = c.repo.get_run(run_id).project_id
        if project_id or (imported and not projects.exists(imported)):
            c.repo.set_project(run_id, project_id)  # the project of another installation is unknown here
        return {"run_id": run_id}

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

    # ---- stage 1 -----------------------------------------------------------------------------

    @app.post("/v1/runs/{run_id}/dsl/generate")
    def dsl_generate(run_id: str, c: Copilots = L) -> dict[str, Any]:
        prompt = c.repo.get_run(run_id).user_intent.text
        return c.dsl.generate(prompt, files=_attachments(c, run_id), run_id=run_id).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/dsl/refine")
    def dsl_refine(run_id: str, body: InstructionBody, c: Copilots = L) -> dict[str, Any]:
        return c.dsl.refine(run_id, body.instruction, body.actor).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/dsl/edit")
    def dsl_edit(run_id: str, body: EditBody, c: Copilots = L) -> dict[str, Any]:
        return c.dsl.submit_human_edit(run_id, body.content, body.rationale, body.actor).model_dump(
            mode="json"
        )

    @app.post("/v1/runs/{run_id}/dsl/apply-change-request")
    def dsl_apply_change_request(run_id: str, body: ChangeRequestBody, c: Copilots = L) -> dict[str, Any]:
        """The stage-1 copilot extends the language with the findings sent back (D-040)."""
        return c.dsl.apply_change_request(run_id, body.actor, body.artifact_id).model_dump(mode="json")

    @app.get("/v1/runs/{run_id}/dsl", response_class=PlainTextResponse)
    def dsl_source(run_id: str, c: Copilots = C) -> str:
        return c.dsl.current_source(run_id) or ""

    # ---- stage 2 -----------------------------------------------------------------------------

    @app.post("/v1/runs/{run_id}/instance/generate")
    def instance_generate(run_id: str, body: TextBody, c: Copilots = L) -> dict[str, Any]:
        return c.instance.generate(run_id, body.text, body.actor).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/instance/refine")
    def instance_refine(run_id: str, body: InstructionBody, c: Copilots = L) -> dict[str, Any]:
        return c.instance.refine(run_id, body.instruction, body.actor).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/instance/edit")
    def instance_edit(run_id: str, body: EditBody, c: Copilots = L) -> dict[str, Any]:
        return c.instance.submit_human_edit(run_id, body.content, body.rationale, body.actor).model_dump(
            mode="json"
        )

    @app.get("/v1/runs/{run_id}/instance")
    def instance_get(run_id: str, c: Copilots = C) -> dict[str, Any]:
        current = c.instance.current(run_id)
        if current is None:
            raise HTTPException(404, "no instance model yet")
        return {"instance": current[0].model_dump(), "gap_report": current[1].model_dump()}

    @app.get("/v1/runs/{run_id}/instance/send-back")
    def instance_send_back_preview(run_id: str, c: Copilots = C) -> dict[str, Any]:
        """What sending back to gate 1 would contain (D-040); deterministic, no LLM."""
        try:
            request = c.instance.change_request(run_id, actor="preview")
        except InvalidTransition as exc:
            if exc.code != "SEND_BACK_EMPTY":
                raise
            return {"items": [], "instruction": "", "stale_stages": []}
        lco = c.repo.get_run(run_id)
        stale, decisions, questions = protocol.later_work(lco, StageId.DSL)
        return {
            "items": [i.model_dump() for i in request.items],
            "instruction": request.instruction(),
            "dsl_status": lco.status(StageId.DSL).value,
            "stale_stages": [s.value for s in stale],
            "superseded_decision_ids": decisions,
            "superseded_question_ids": questions,
        }

    @app.post("/v1/runs/{run_id}/instance/send-back")
    def instance_send_back(run_id: str, body: SendBackBody, c: Copilots = C) -> dict[str, Any]:
        """Send the gaps of stage 2 to gate 1, in place or in a branch run (D-040, D-041).

        Reopens stage 1 and stores the change request; the stage-1 copilot then works on it via
        ``POST /v1/runs/{run_id}/dsl/apply-change-request`` (an LLM call, so a separate request).
        """
        if not body.actor.strip():
            raise InvalidTransition("ACTOR_REQUIRED", "a supervisor name is required")
        return send_back_gaps(
            c,
            run_id,
            body.actor.strip(),
            body.components,
            body.include_diagnostics,
            body.note,
            body.branch,
            body.name,
        ).to_json()

    @app.get("/v1/runs/{run_id}/instance/analysis")
    def instance_analysis(run_id: str, c: Copilots = C) -> dict[str, Any]:
        """mal-toolbox validation and analysis; entry points/targets from the stage-3 config."""
        try:
            report = analyse_run(c, run_id)
        except (ValueError, LookupError) as exc:
            raise HTTPException(422, str(exc)) from exc
        if report is None:
            raise HTTPException(404, "no language and instance model yet")
        return report.model_dump(mode="json")

    # ---- mal-toolbox (WP4b) ------------------------------------------------------------------

    @app.post("/v1/toolbox/validate")
    async def toolbox_validate(
        language: UploadFile = File(...), model: UploadFile = File(...)
    ) -> dict[str, Any]:
        """Validate any mal-toolbox model file (JSON/YAML) against a language (.mal/.mar/.json/.yml)."""
        _, report = analyse_files(
            await language.read(), language.filename or "language.mal", await model.read()
        )
        return report.model_dump(mode="json")

    @app.post("/v1/toolbox/analyze")
    async def toolbox_analyze(
        language: UploadFile = File(...),
        model: UploadFile = File(...),
        options: str = Form("{}", description="JSON of AnalysisOptions"),
        c: Copilots = C,
    ) -> dict[str, Any]:
        """Validate, then analyse reachability, defenses, variants and association cuts."""
        try:
            request = AnalysisOptions.model_validate(json.loads(options)).to_request(
                c.settings.analysis_max_cut_size
            )
            _, report = analyse_files(
                await language.read(), language.filename or "language.mal", await model.read(), request
            )
        except (json.JSONDecodeError, ValidationError, ValueError, LookupError) as exc:
            raise HTTPException(422, str(exc)) from exc
        return report.model_dump(mode="json")

    # ---- stage 3 -----------------------------------------------------------------------------

    @app.post("/v1/runs/{run_id}/simulation/configure")
    def sim_configure(run_id: str, body: TextBody, c: Copilots = L) -> dict[str, Any]:
        return c.simulation.configure(run_id, body.text, body.actor).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/simulation/generate")
    def sim_generate(run_id: str, body: TextBody, c: Copilots = L) -> dict[str, Any]:
        """Same as ``configure``; the UI uses one verb for all three stages."""
        return c.simulation.configure(run_id, body.text, body.actor).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/simulation/refine")
    def sim_refine(run_id: str, body: InstructionBody, c: Copilots = L) -> dict[str, Any]:
        return c.simulation.refine(run_id, body.instruction, body.actor).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/simulation/edit")
    def sim_edit(run_id: str, body: EditBody, c: Copilots = L) -> dict[str, Any]:
        return c.simulation.submit_human_edit(run_id, body.content, body.rationale, body.actor).model_dump(
            mode="json"
        )

    @app.post("/v1/runs/{run_id}/simulation/run")
    def sim_run(run_id: str, c: Copilots = L) -> dict[str, Any]:
        return c.simulation.run_simulation(run_id)

    @app.get("/v1/runs/{run_id}/simulation/status")
    def sim_status(run_id: str, c: Copilots = C) -> dict[str, Any]:
        """Which results exist (the MVP runs synchronously; WP6 adds progress reporting)."""
        lco = c.repo.get_run(run_id)

        def latest(kind: ArtifactKind) -> dict[str, Any] | None:
            artifact = lco.latest_artifact(StageId.SIMULATION, kind)
            return artifact.model_dump(mode="json") if artifact else None

        metrics = latest(ArtifactKind.METRICS)
        return {
            "state": "done" if metrics else "not_run",
            "config_approved": lco.status(StageId.SIMULATION).value == "approved",
            "sim_results": latest(ArtifactKind.SIM_RESULTS),
            "metrics": metrics,
            "report": latest(ArtifactKind.ANALYST_REPORT),
        }

    @app.get("/v1/runs/{run_id}/simulation/metrics")
    def sim_metrics(run_id: str, c: Copilots = C) -> dict[str, Any]:
        """Metrics plus the top attack paths linked to design decisions (WP5 M6)."""
        return {"metrics": c.simulation.metrics(run_id), "findings": c.simulation.findings(run_id)}

    @app.post("/v1/runs/{run_id}/simulation/report")
    def sim_report(run_id: str, c: Copilots = L) -> dict[str, Any]:
        return c.simulation.write_report(run_id).model_dump(mode="json")

    @app.get("/v1/runs/{run_id}/simulation/report", response_class=PlainTextResponse)
    def sim_report_text(run_id: str, links: bool = True, c: Copilots = C) -> str:
        return c.simulation.render_report(run_id, links=links)

    # ---- gates -------------------------------------------------------------------------------

    @app.get("/v1/runs/{run_id}/gates/{stage}")
    def gate_status(run_id: str, stage: StageId, c: Copilots = C) -> dict[str, Any]:
        return protocol.gate_conditions(c.repo.get_run(run_id), stage)

    @app.post("/v1/runs/{run_id}/gates/{stage}/approve")
    def gate_approve(run_id: str, stage: StageId, body: ApproveBody, c: Copilots = L) -> dict[str, Any]:
        return c.service(stage).approve(run_id, body.actor, body.comment).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/gates/{stage}/regenerate-digest")
    def gate_regenerate_digest(run_id: str, stage: StageId, c: Copilots = L) -> dict[str, Any]:
        return c.service(stage).regenerate_digest(run_id).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/gates/{stage}/override")
    def gate_override(run_id: str, stage: StageId, body: OverrideBody, c: Copilots = C) -> dict[str, Any]:
        return (
            c.service(stage)
            .override(run_id, body.actor, body.decision_ids, body.reason)
            .model_dump(mode="json")
        )

    @app.post("/v1/runs/{run_id}/gates/{stage}/reopen")
    def gate_reopen(run_id: str, stage: StageId, body: ReopenBody, c: Copilots = C) -> dict[str, Any]:
        return protocol.reopen(c.repo, run_id, stage, body.actor, body.reason).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/branches")
    def create_branch(run_id: str, body: BranchBody, c: Copilots = C) -> dict[str, Any]:
        """Reopen ``stage`` in a new branch run; this run stays as it is (D-041)."""
        if not body.actor.strip():
            raise InvalidTransition("ACTOR_REQUIRED", "a supervisor name is required")
        return pipeline_reopen(
            c, run_id, body.stage, body.actor.strip(), body.reason, branch=True, name=body.name
        ).to_json()

    # ---- images (D-037) ----------------------------------------------------------------------

    @app.post("/v1/runs/{run_id}/images")
    async def image_describe(
        run_id: str,
        stage: StageId = Form(...),
        file: UploadFile | None = File(default=None),
        attachment_sha256: str | None = Form(default=None),
        c: Copilots = L,
    ) -> dict[str, Any]:
        """Describe an uploaded image (or an image attachment of the user intent) as text."""
        if file is not None:
            filename, data = file.filename or "image", await file.read()
        elif attachment_sha256:
            intent = c.repo.get_run(run_id).user_intent
            ref = next((a for a in intent.attachments if a.sha256 == attachment_sha256), None)
            if ref is None:
                raise InvalidTransition("UNKNOWN_ATTACHMENT", f"no attachment {attachment_sha256}")
            filename, data = ref.filename, c.blobs.get(ref.blob_uri, ref.sha256)
        else:
            raise InvalidTransition("NO_IMAGE", "send a file or an attachment_sha256")
        return c.service(stage).describe_image(run_id, filename, data).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/images/{image_id}/correct")
    def image_correct(run_id: str, image_id: str, body: CorrectionBody, c: Copilots = C) -> dict[str, Any]:
        """The supervisor's correction of a description; it supersedes the model's text."""
        if not body.actor.strip():
            raise InvalidTransition("ACTOR_REQUIRED", "a supervisor name is required")
        previous = c.repo.get_run(run_id).image_description(image_id)
        if previous is None:
            raise InvalidTransition("UNKNOWN_IMAGE", f"unknown image description {image_id}")
        service = c.service(previous.stage)
        return service.correct_image_description(run_id, image_id, body.text, body.actor.strip()).model_dump(
            mode="json"
        )

    @app.get("/v1/runs/{run_id}/images/{image_id}/content")
    def image_content(run_id: str, image_id: str, c: Copilots = C) -> Response:
        image = c.repo.get_run(run_id).image_description(image_id)
        if image is None:
            raise HTTPException(404, f"unknown image description {image_id}")
        return Response(c.blobs.get(image.blob_uri, image.sha256), media_type=image.media_type)

    @app.get("/v1/runs/{run_id}/attachments/{sha256}/content")
    def attachment_content(run_id: str, sha256: str, c: Copilots = C) -> Response:
        intent = c.repo.get_run(run_id).user_intent
        ref = next((a for a in intent.attachments if a.sha256 == sha256), None)
        if ref is None:
            raise HTTPException(404, f"no attachment {sha256}")
        return Response(c.blobs.get(ref.blob_uri, ref.sha256), media_type=ref.media_type)

    # ---- open questions ----------------------------------------------------------------------

    @app.post("/v1/runs/{run_id}/questions/{question_id}/answer")
    def answer_question(run_id: str, question_id: str, body: AnswerBody, c: Copilots = C) -> dict[str, Any]:
        """The supervisor answers an open question (D-034); no LLM call, no stage transition."""
        if not body.actor.strip():
            raise InvalidTransition("ACTOR_REQUIRED", "a supervisor name is required")
        question = c.repo.resolve_open_question(run_id, question_id, body.resolution, body.actor.strip())
        return question.model_dump(mode="json")

    # ---- legacy MAL-LLM contract -------------------------------------------------------------

    @app.post("/generate-mal", response_model=None)
    async def generate_mal(
        prompt: str = Form(...),
        api_key: str | None = Form(default=None),
        files: list[UploadFile] = File(default=[]),
        c: Copilots = C,
    ) -> dict[str, Any] | JSONResponse:
        """Original endpoint of MAL-LLM: ``{status, mal_code, compiler_status, parsed_json}``.

        The ``api_key`` form field is deprecated (WP3 M2): if the old frontend sends a Gemini key,
        it is still used for this request (Gemini Developer API, key never stored or logged);
        without it the server-side credentials apply (D-005).
        """
        uploads = [(f.filename or "upload", await f.read()) for f in files]
        service = c.dsl
        if api_key:
            log.warning("/generate-mal: the api_key form field is deprecated; use server-side credentials")
            service = _with_request_key(c, api_key).dsl
        result = service.generate(prompt, uploads)
        response = service.legacy_response(result)
        if response["status"] != "success":  # no language at all - as in the original backend
            return JSONResponse(status_code=500, content={**response, "error": response["compiler_status"]})
        return response

    _mount_frontend(app, get_settings().frontend_dist)
    return app


def _with_request_key(c: Copilots, api_key: str) -> Copilots:
    """Services for one legacy request that uses the caller's Gemini API key (same storage)."""
    settings = c.settings.model_copy(
        update={"llm_provider": "gemini", "gemini_use_vertex": False, "gemini_api_key": SecretStr(api_key)}
    )
    return with_settings(c, settings)


def _attachments(c: Copilots, run_id: str) -> list[tuple[str, bytes]]:
    intent = c.repo.get_run(run_id).user_intent
    return [(a.filename, c.blobs.get(a.blob_uri, a.sha256)) for a in intent.attachments]


API_PREFIXES = ("v1/", "health", "generate-mal", "docs", "redoc", "openapi.json")


def _mount_frontend(app: FastAPI, dist: str | None) -> None:
    """Serve the built single-page app (UI spec) from the same origin as the API (D-030).

    Files that exist in ``dist`` are returned as they are; every other non-API path returns
    ``index.html`` so that client-side routes such as ``/runs/<id>/dsl`` survive a reload.
    """
    if not dist:
        return
    root = Path(dist).resolve()
    index = root / "index.html"
    if not index.is_file():
        log.warning("MALC_FRONTEND_DIST=%s has no index.html; the UI is not served", dist)
        return

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str) -> FileResponse:
        if path.startswith(API_PREFIXES):
            raise HTTPException(404, f"no endpoint /{path}")
        candidate = (root / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(root):
            cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            return FileResponse(candidate, headers={"Cache-Control": cache})
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


app = create_app()
