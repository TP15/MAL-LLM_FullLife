"""Stage endpoints: stage 1-3 operations, mal-toolbox checks, gates, images and open questions.

Installed by :func:`mal_copilot.api.app.create_app`; ``C`` gives the copilots of the server configuration,
``L`` those of the request's LLM selection (X-LLM-* headers, D-029).
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse, Response
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from mal_copilot.analysis.report import AnalysisOptions, analyse_files
from mal_copilot.api.bodies import (
    AnswerBody,
    ApproveBody,
    BranchBody,
    ChangeRequestBody,
    CorrectionBody,
    DismissBody,
    EditBody,
    InstructionBody,
    OverrideBody,
    ReopenBody,
    SendBackBody,
    TextBody,
)
from mal_copilot.api.run_routes import _attachments
from mal_copilot.errors import (
    InvalidTransition,
)
from mal_copilot.lco import protocol
from mal_copilot.lco.models import ArtifactKind, StageId
from mal_copilot.pipeline import (
    Copilots,
    analyse_run,
    send_back_gaps,
)
from mal_copilot.pipeline import reopen as pipeline_reopen


def install(app: FastAPI, C: Any, L: Any) -> None:  # noqa: N803 - the dependency names of the handlers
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
        # compiling and analysing is CPU-bound: off the event loop (D-080)
        _, report = await run_in_threadpool(
            analyse_files, await language.read(), language.filename or "language.mal", await model.read()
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
        language_bytes, model_bytes = await language.read(), await model.read()
        try:
            request = AnalysisOptions.model_validate(json.loads(options)).to_request(
                c.settings.analysis_max_cut_size
            )
            _, report = await run_in_threadpool(  # CPU-bound: off the event loop (D-080)
                analyse_files, language_bytes, language.filename or "language.mal", model_bytes, request
            )
        except (json.JSONDecodeError, ValidationError, ValueError, LookupError) as exc:
            raise HTTPException(422, str(exc)) from exc
        return report.model_dump(mode="json")

    # ---- stage 3 -----------------------------------------------------------------------------

    @app.post("/v1/runs/{run_id}/simulation/generate")
    def sim_generate(run_id: str, body: TextBody, c: Copilots = L) -> dict[str, Any]:
        """Configure the simulation from an analysis intent (the UI uses one verb for all three stages)."""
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
        """Which results exist (the simulation runs synchronously in the request)."""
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

    @app.get("/v1/runs/{run_id}/simulation/trace")
    def sim_trace(
        run_id: str, variant: str = "baseline", iteration: int = 0, c: Copilots = C
    ) -> dict[str, Any]:
        """One iteration replayed step by step, per attacker (D-064). Deterministic, not stored."""
        return c.simulation.trace(run_id, variant, iteration)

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
        upload = (file.filename or "image", await file.read()) if file is not None else None

        def describe() -> dict[str, Any]:  # bucket reads and a vision LLM call: off the event loop (D-080)
            if upload is not None:
                filename, data = upload
            elif attachment_sha256:
                intent = c.repo.get_run(run_id).user_intent
                ref = next((a for a in intent.attachments if a.sha256 == attachment_sha256), None)
                if ref is None:
                    raise InvalidTransition("UNKNOWN_ATTACHMENT", f"no attachment {attachment_sha256}")
                filename, data = ref.filename, c.blobs.get(ref.blob_uri, ref.sha256)
            else:
                raise InvalidTransition("NO_IMAGE", "send a file or an attachment_sha256")
            return c.service(stage).describe_image(run_id, filename, data).model_dump(mode="json")

        return await run_in_threadpool(describe)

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

    @app.post("/v1/runs/{run_id}/questions/{question_id}/dismiss")
    def dismiss_question(run_id: str, question_id: str, body: DismissBody, c: Copilots = C) -> dict[str, Any]:
        """The supervisor marks an open question as not relevant (D-078); no copilot sees it any more."""
        if not body.actor.strip():
            raise InvalidTransition("ACTOR_REQUIRED", "a supervisor name is required")
        question = c.repo.dismiss_open_question(run_id, question_id, body.actor.strip(), body.reason)
        return question.model_dump(mode="json")

    @app.post("/v1/runs/{run_id}/questions/{question_id}/restore")
    def restore_question(run_id: str, question_id: str, c: Copilots = C) -> dict[str, Any]:
        """Undo a dismissal (D-078): the question is open again."""
        return c.repo.restore_open_question(run_id, question_id).model_dump(mode="json")
