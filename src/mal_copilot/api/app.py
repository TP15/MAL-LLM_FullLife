"""HTTP API (FastAPI), deployed as a Google Cloud Run service.

Endpoints (synchronous, D-012; handlers stay thin so they can move behind a queue later)::

    GET  /health
    POST /v1/runs                                  create a run (user intent + files)
    GET  /v1/runs                                  list runs
    GET  /v1/runs/{run_id}                         LCO view (without blob contents)
    GET  /v1/runs/{run_id}/context/{stage}         assembled context (debugging, evaluation)
    POST /v1/runs/{run_id}/dsl/generate | refine | edit
    POST /v1/runs/{run_id}/instance/generate | refine | edit
    GET  /v1/runs/{run_id}/instance
    POST /v1/runs/{run_id}/simulation/configure | refine | edit | run | report
    GET  /v1/runs/{run_id}/simulation/report       rendered Markdown of the validated report
    POST /v1/runs/{run_id}/gates/{stage}/approve | override | reopen
    GET  /v1/runs/{run_id}/export                  complete run export (LCO + blobs)
    GET  /v1/runs/{run_id}/instance/analysis       mal-toolbox analysis of the current instance model
    POST /v1/toolbox/validate                      validate a mal-toolbox model file (language + model)
    POST /v1/toolbox/analyze                       validate + qualitative attack-graph analysis
    POST /generate-mal                             legacy MAL-LLM contract (form fields)

Domain errors are mapped to HTTP status codes: invalid protocol transitions -> 409, unknown runs
-> 404, schema/caps violations -> 422, LLM transport problems -> 502.
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, ValidationError

from mal_copilot import __version__
from mal_copilot.analysis.report import AnalysisOptions, analyse_files
from mal_copilot.config import get_settings
from mal_copilot.errors import (
    CapExceeded,
    InvalidTransition,
    LLMOutputError,
    LLMTransportError,
    MalCopilotError,
    RunNotFound,
    StageFailed,
)
from mal_copilot.lco import protocol
from mal_copilot.lco.assembler import assemble
from mal_copilot.lco.export import export_run
from mal_copilot.lco.models import StageId
from mal_copilot.pipeline import Copilots, analyse_run, build_copilots
from mal_copilot.stages.stage1_dsl.service import Stage1Service
from mal_copilot.stages.stage2_instance.service import Stage2Service
from mal_copilot.stages.stage3_sim.service import Stage3Service

log = logging.getLogger(__name__)


@lru_cache
def get_copilots() -> Copilots:
    return build_copilots(get_settings())


class PromptBody(BaseModel):
    prompt: str


class InstructionBody(BaseModel):
    instruction: str
    actor: str = "user"


class EditBody(BaseModel):
    content: dict[str, Any]
    rationale: str | None = None
    actor: str = "user"


class TextBody(BaseModel):
    text: str
    actor: str = "user"


class ApproveBody(BaseModel):
    actor: str
    comment: str | None = None


class OverrideBody(BaseModel):
    actor: str
    decision_ids: list[str]
    reason: str


class ReopenBody(BaseModel):
    actor: str
    reason: str


_STATUS = {
    InvalidTransition: 409,
    RunNotFound: 404,
    CapExceeded: 422,
    LLMOutputError: 422,
    StageFailed: 422,
    LLMTransportError: 502,
}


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

    @app.exception_handler(MalCopilotError)
    async def domain_error(_: Request, exc: MalCopilotError) -> JSONResponse:
        status = next((code for cls, code in _STATUS.items() if isinstance(exc, cls)), 400)
        return JSONResponse(status_code=status, content={"code": exc.code, "message": exc.message})

    C = Depends(copilots_dependency)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    # ---- runs --------------------------------------------------------------------------------

    @app.post("/v1/runs")
    async def create_run(
        prompt: str = Form(...), files: list[UploadFile] = File(default=[]), c: Copilots = C
    ) -> dict[str, str]:
        uploads = [(f.filename or "upload", await f.read()) for f in files]
        return {"run_id": c.dsl.create_run(prompt, uploads)}

    @app.get("/v1/runs")
    def list_runs(c: Copilots = C) -> list[dict[str, Any]]:
        return [s.model_dump(mode="json") for s in c.repo.list_runs()]

    @app.get("/v1/runs/{run_id}")
    def get_run(run_id: str, c: Copilots = C) -> dict[str, Any]:
        return c.repo.get_run(run_id).model_dump(mode="json")

    @app.get("/v1/runs/{run_id}/context/{stage}", response_class=PlainTextResponse)
    def get_context(run_id: str, stage: StageId, task: str = "", c: Copilots = C) -> str:
        return assemble(c.repo.get_run(run_id), c.blobs, stage, task).render()

    @app.get("/v1/runs/{run_id}/export")
    def get_export(run_id: str, with_blobs: bool = True, c: Copilots = C) -> dict[str, Any]:
        return export_run(c.repo, c.blobs, run_id, with_blobs)

    # ---- stage 1 -----------------------------------------------------------------------------

    @app.post("/v1/runs/{run_id}/dsl/generate")
    def dsl_generate(run_id: str, c: Copilots = C) -> dict[str, Any]:
        prompt = c.repo.get_run(run_id).user_intent.text
        return c.dsl.generate(prompt, files=_attachments(c, run_id), run_id=run_id).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/dsl/refine")
    def dsl_refine(run_id: str, body: InstructionBody, c: Copilots = C) -> dict[str, Any]:
        return c.dsl.refine(run_id, body.instruction, body.actor).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/dsl/edit")
    def dsl_edit(run_id: str, body: EditBody, c: Copilots = C) -> dict[str, Any]:
        return c.dsl.submit_human_edit(run_id, body.content, body.rationale, body.actor).model_dump(
            mode="json"
        )

    @app.get("/v1/runs/{run_id}/dsl", response_class=PlainTextResponse)
    def dsl_source(run_id: str, c: Copilots = C) -> str:
        return c.dsl.current_source(run_id) or ""

    # ---- stage 2 -----------------------------------------------------------------------------

    @app.post("/v1/runs/{run_id}/instance/generate")
    def instance_generate(run_id: str, body: TextBody, c: Copilots = C) -> dict[str, Any]:
        return c.instance.generate(run_id, body.text, body.actor).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/instance/refine")
    def instance_refine(run_id: str, body: InstructionBody, c: Copilots = C) -> dict[str, Any]:
        return c.instance.refine(run_id, body.instruction, body.actor).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/instance/edit")
    def instance_edit(run_id: str, body: EditBody, c: Copilots = C) -> dict[str, Any]:
        return c.instance.submit_human_edit(run_id, body.content, body.rationale, body.actor).model_dump(
            mode="json"
        )

    @app.get("/v1/runs/{run_id}/instance")
    def instance_get(run_id: str, c: Copilots = C) -> dict[str, Any]:
        current = c.instance.current(run_id)
        if current is None:
            raise HTTPException(404, "no instance model yet")
        return {"instance": current[0].model_dump(), "gap_report": current[1].model_dump()}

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
    def sim_configure(run_id: str, body: TextBody, c: Copilots = C) -> dict[str, Any]:
        return c.simulation.configure(run_id, body.text, body.actor).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/simulation/refine")
    def sim_refine(run_id: str, body: InstructionBody, c: Copilots = C) -> dict[str, Any]:
        return c.simulation.refine(run_id, body.instruction, body.actor).model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/simulation/edit")
    def sim_edit(run_id: str, body: EditBody, c: Copilots = C) -> dict[str, Any]:
        return c.simulation.submit_human_edit(run_id, body.content, body.rationale, body.actor).model_dump(
            mode="json"
        )

    @app.post("/v1/runs/{run_id}/simulation/run")
    def sim_run(run_id: str, c: Copilots = C) -> dict[str, Any]:
        return c.simulation.run_simulation(run_id)

    @app.post("/v1/runs/{run_id}/simulation/report")
    def sim_report(run_id: str, c: Copilots = C) -> dict[str, Any]:
        return c.simulation.write_report(run_id).model_dump(mode="json")

    @app.get("/v1/runs/{run_id}/simulation/report", response_class=PlainTextResponse)
    def sim_report_text(run_id: str, c: Copilots = C) -> str:
        return c.simulation.render_report(run_id)

    # ---- gates -------------------------------------------------------------------------------

    @app.post("/v1/runs/{run_id}/gates/{stage}/approve")
    def gate_approve(run_id: str, stage: StageId, body: ApproveBody, c: Copilots = C) -> dict[str, Any]:
        return c.service(stage).approve(run_id, body.actor, body.comment).model_dump(mode="json")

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

    return app


def _with_request_key(c: Copilots, api_key: str) -> Copilots:
    """Services for one legacy request that uses the caller's Gemini API key (same storage)."""
    from pydantic import SecretStr

    from mal_copilot.llm.factory import build_llm

    settings = c.settings.model_copy(
        update={"llm_provider": "gemini", "gemini_use_vertex": False, "gemini_api_key": SecretStr(api_key)}
    )
    llm = build_llm(settings, c.repo)
    args = (c.repo, c.blobs, llm, settings)
    return Copilots(
        settings, c.repo, c.blobs, llm, Stage1Service(*args), Stage2Service(*args), Stage3Service(*args)
    )


def _attachments(c: Copilots, run_id: str) -> list[tuple[str, bytes]]:
    intent = c.repo.get_run(run_id).user_intent
    return [(a.filename, c.blobs.get(a.blob_uri, a.sha256)) for a in intent.attachments]


app = create_app()
