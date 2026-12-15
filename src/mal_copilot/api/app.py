"""HTTP API (FastAPI), deployed as a Google Cloud Run service together with the web UI.

Endpoints (synchronous, D-012; handlers stay thin so they can move behind a queue later)::

    GET  /health
    GET|POST|DELETE /v1/session                    access-code session of a public deployment (D-033)
    GET  /v1/llm/models                            selectable providers and models (UI settings)
    POST /v1/llm/check                             test the key/model given in the X-LLM-* headers
    GET|PUT|DELETE /v1/settings                    settings changed in the running tool (D-074)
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
    GET  /v1/docs, /v1/docs/content?path=          READMEs and docs/ of the project (D-065)
    GET  /v1/runs/{run_id}/export                  complete run export (LCO + blobs)
    GET  /v1/runs/{run_id}/handoff/{stage}         hand-over package of a stage (zip)
    POST /v1/runs/{run_id}/dsl/generate | refine | edit | apply-change-request
    POST /v1/runs/{run_id}/instance/generate | refine | edit
    GET  /v1/runs/{run_id}/instance
    GET  /v1/runs/{run_id}/instance/send-back      preview: gaps + errors that would go to gate 1
    POST /v1/runs/{run_id}/instance/send-back      send them to gate 1, in place or as a branch run
    POST /v1/runs/{run_id}/branches                reopen a stage in a branch run (run unchanged)
    GET  /v1/runs/{run_id}/instance/analysis       mal-toolbox analysis of the current instance model
    POST /v1/runs/{run_id}/simulation/generate | refine | edit | run | report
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

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import SecretStr
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from mal_copilot import __version__
from mal_copilot.api import (
    access,
    docs_routes,
    eval_routes,
    project_routes,
    run_routes,
    settings_routes,
    stage_routes,
)
from mal_copilot.api.llm_access import (
    LLMSelection,
    LLMSelectionRejected,
    catalogue,
    legacy_key_settings,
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
    RunDeleteRefused,
    RunNotFound,
    StageFailed,
)
from mal_copilot.evaluation.experiments import ExperimentConflict, ExperimentError, ExperimentNotFound
from mal_copilot.lco.origin import ApiOriginMiddleware
from mal_copilot.llm.base import CallContext
from mal_copilot.llm.factory import LLMNotConfigured
from mal_copilot.llm.providers import preload_sdks
from mal_copilot.pipeline import (
    Copilots,
    build_copilots,
    with_settings,
)
from mal_copilot.projects import ProjectConflict, ProjectError, ProjectNotFound
from mal_copilot.runtime_settings import SettingsRejected
from mal_copilot.stages.common.images import ImageRejected
from mal_copilot.stages.stage1_dsl.base_language import BaseLanguageError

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
    RunDeleteRefused: 409,
    BaseLanguageError: 422,
    SettingsRejected: 422,
}


def _error(status: int, code: str, message: str, details: Any = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code, "message": message, "details": details})


def _selection(request: Request) -> LLMSelection | None:
    return getattr(request.state, "llm_selection", None)


def create_app(copilots_dependency: Any = get_copilots) -> FastAPI:
    preload_sdks()  # requests run in a thread pool: no concurrent first import of the SDKs (D-079)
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
        elif isinstance(exc, SettingsRejected):
            details = [{"key": k, "message": m} for k, m in exc.errors.items()]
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

    # D-074: /v1/settings works on the start configuration; every other route sees the stored overrides.
    settings_routes.install(app, copilots_dependency)
    copilots_dependency = settings_routes.configured(copilots_dependency)
    C = Depends(copilots_dependency)

    def llm_copilots(request: Request, c: Copilots = C) -> Copilots:
        """Copilots for this request: the X-LLM-* headers select provider, models and key."""
        selection = selection_from_headers(request.headers)
        request.state.llm_selection = selection
        return c if selection is None else with_settings(c, settings_for(c.settings, selection))

    L = Depends(llm_copilots)

    eval_routes.install(app, copilots_dependency)  # WP7: /v1/eval/...
    project_routes.install(app, copilots_dependency)  # D-049: /v1/projects/...
    docs_routes.install(app)  # D-065: /v1/docs (READMEs and docs/ for the UI)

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

    run_routes.install(app, C, L)
    stage_routes.install(app, C, L)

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
        # LLM calls and malc block for minutes: off the event loop, or every other request waits (D-079)
        result = await run_in_threadpool(service.generate, prompt, uploads)
        response = service.legacy_response(result)
        if response["status"] != "success":  # no language at all - as in the original backend
            return JSONResponse(status_code=500, content={**response, "error": response["compiler_status"]})
        return response

    _mount_frontend(app, get_settings().frontend_dist)
    return app


def _with_request_key(c: Copilots, api_key: str) -> Copilots:
    """Services for one legacy request that uses the caller's Gemini API key (same storage)."""
    return with_settings(c, legacy_key_settings(c.settings, api_key))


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
