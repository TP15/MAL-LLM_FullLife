"""Shared exception types.

Every exception carries a machine-readable ``code`` so that the API layer can map it to an HTTP
status (see :mod:`mal_copilot.api.app`) and the evaluation scripts can count failure classes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from mal_copilot.lco.models import Diagnostic


class MalCopilotError(Exception):
    """Base class of all domain errors."""

    code: str = "ERROR"

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code


class InvalidTransition(MalCopilotError):
    """A Validated Handoff Protocol operation violated the transition table (WP2 §8.2)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message, code)


class CapExceeded(MalCopilotError):
    """A text field exceeded a configurable cap (D-003, D-013)."""

    code = "CAP_EXCEEDED"

    def __init__(self, diagnostics: list[Diagnostic]) -> None:
        super().__init__("; ".join(d.message for d in diagnostics))
        self.diagnostics = diagnostics


class BlobIntegrityError(MalCopilotError):
    """Stored blob content does not match the expected sha256."""

    code = "BLOB_INTEGRITY"


class RunNotFound(MalCopilotError):
    code = "RUN_NOT_FOUND"


class RunDeleteRefused(MalCopilotError):
    """A run of an evaluation experiment cannot be deleted on its own (D-063, HTTP 409)."""

    code = "RUN_IN_EXPERIMENT"


class DuplicateRun(MalCopilotError):
    code = "DUPLICATE_RUN"


class ConcurrentModification(MalCopilotError):
    """Optimistic concurrency check on the run document failed (another writer was faster)."""

    code = "CONCURRENT_MODIFICATION"


class LLMTransportError(MalCopilotError):
    """The provider could not be reached or kept failing after transport retries."""

    code = "LLM_TRANSPORT"


class LLMOutputError(MalCopilotError):
    """The provider answered, but the answer does not satisfy the requested schema."""

    code = "LLM_OUTPUT"

    def __init__(self, raw_text: str, validation_errors: list[dict[str, Any]] | str) -> None:
        super().__init__(f"LLM output failed validation: {validation_errors}")
        self.raw_text = raw_text
        self.validation_errors = validation_errors
        self.usage: Any = None  # LLMUsage of the failed call, filled in by the LLM layer


class LLMOutputTruncated(LLMOutputError):
    """The answer hit the output-token budget and is incomplete (D-038).

    Retrying with the same budget cannot help, so the repair loop stops on this error.
    """

    code = "LLM_OUTPUT_TRUNCATED"


class FixtureMissing(MalCopilotError):
    """The offline :class:`~mal_copilot.llm.fake.FakeLLMClient` has no fixture for a call."""

    code = "FIXTURE_MISSING"


class StageFailed(MalCopilotError):
    """A stage copilot exhausted its retries without producing a valid artifact."""

    code = "STAGE_FAILED"

    def __init__(self, message: str, diagnostics: list[Diagnostic] | None = None) -> None:
        super().__init__(message)
        self.diagnostics = diagnostics or []


class AnswerSourceMixed(MalCopilotError):
    """A run would mix recorded (replay) and live model answers, or two replay sets (D-061, HTTP 409)."""

    code = "ANSWER_SOURCE_MIXED"
