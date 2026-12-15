"""Request bodies of the HTTP API.

``actor`` fields use :data:`Actor`: the evaluation engine's reserved actor is refused (D-062).
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel

from mal_copilot.lco.models import StageId
from mal_copilot.lco.origin import EVAL_ACTOR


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


class DismissBody(BaseModel):
    actor: Actor
    reason: str | None = None
