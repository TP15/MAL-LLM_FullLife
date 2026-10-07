"""Result objects returned by the stage services (and serialised by the API)."""

from __future__ import annotations

from pydantic import BaseModel

from mal_copilot.lco.models import Diagnostic, StageId, StageStatus


class StageRunResult(BaseModel):
    """Outcome of one copilot operation (generate, refine, edit, configure, ...)."""

    run_id: str
    stage: StageId
    status: StageStatus
    passed: bool
    attempts: int
    primary_artifact_id: str | None
    diagnostics: list[Diagnostic]
    decision_ids: list[str] = []
    question_ids: list[str] = []
    message: str = ""
