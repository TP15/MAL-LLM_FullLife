"""Validator-driven generate-and-repair loop (WP3 M4, D-008), shared by all stages.

::

    generate ─▶ validate ─(pass)─▶ done
                   │
                 (fail)
                   ▼
    repair (patch | full) ─▶ validate ─▶ ... up to MALC_MAX_RETRIES repairs

The loop is generic over the artifact type ``T`` (a Pydantic model). The stage supplies an
``evaluate`` callback that validates a candidate *and* stores it as a new artifact version with its
:class:`~mal_copilot.lco.models.ValidationResult`, so that every attempt is auditable in the LCO.

Repair strategies (D-008)
-------------------------
``patch`` (default)
    The copilot answers with JSON-Patch operations (RFC 6902 subset: add/remove/replace) against
    the last attempt; the patch is applied deterministically and the result re-validated. Values
    are transported as JSON-encoded strings (``value_json``) because structured-output schemas
    cannot express "any JSON value". After ``patch_failures_before_full`` patches that could not be
    applied, the loop falls back to ``full``.
``full``
    The copilot regenerates the complete artifact, seeing the last attempt and its diagnostics.

The strategy is a setting so that the evaluation can ablate it.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Generic, Literal, TypeVar

import jsonpatch
from pydantic import BaseModel, Field, ValidationError

from mal_copilot.config import Settings
from mal_copilot.errors import LLMOutputError, LLMOutputTruncated
from mal_copilot.lco.models import Diagnostic, Severity, StageId, ValidationResult
from mal_copilot.llm.base import CallContext, LLMClient
from mal_copilot.storage.base import sha256_hex

T = TypeVar("T", bound=BaseModel)

#: repair prompts (shown in the prompt catalogue, D-050); the system prompt stays the one of the stage
PATCH_INSTRUCTION = (
    "The artifact below failed deterministic validation. Return JSON-Patch operations "
    "(add/remove/replace, JSON Pointer paths, values as JSON-encoded strings in value_json) that "
    "fix ALL listed problems. Change nothing else."
)
FULL_RETRY_HEADER = "YOUR PREVIOUS ATTEMPT WAS REJECTED BY THE VALIDATOR."
FULL_RETRY_FOOTER = "Return a complete corrected artifact."
log = logging.getLogger(__name__)


class PatchOperation(BaseModel):
    op: Literal["add", "remove", "replace"]
    path: str = Field(description="JSON Pointer, e.g. /categories/0/assets/2/attack_steps/1/reaches")
    value_json: str | None = Field(
        default=None, description="New value encoded as a JSON string (omit for 'remove')."
    )


class PatchProposal(BaseModel):
    operations: list[PatchOperation]
    explanation: str = Field(description="One sentence: what the patch fixes.")


def apply_patch(document: dict[str, Any], operations: list[PatchOperation]) -> dict[str, Any]:
    """Apply ``operations`` to a copy of ``document``. Raises ``ValueError`` if not applicable."""
    ops = []
    for op in operations:
        entry: dict[str, Any] = {"op": op.op, "path": op.path}
        if op.op != "remove":
            if op.value_json is None:
                raise ValueError(f"{op.op} at {op.path} needs value_json")
            try:
                entry["value"] = json.loads(op.value_json)
            except json.JSONDecodeError as exc:
                raise ValueError(f"value_json at {op.path} is not valid JSON: {exc}") from exc
        ops.append(entry)
    try:
        result: dict[str, Any] = jsonpatch.apply_patch(document, ops, in_place=False)
    except (jsonpatch.JsonPatchException, jsonpatch.JsonPointerException) as exc:
        raise ValueError(f"patch cannot be applied: {exc}") from exc
    return result


def diagnostics_from_output_error(exc: LLMOutputError) -> list[Diagnostic]:
    """Turn a schema-validation failure of an LLM answer into ``SCHEMA_*`` diagnostics."""
    if isinstance(exc, LLMOutputTruncated):
        return [Diagnostic(severity=Severity.ERROR, code=exc.code, message=str(exc.validation_errors))]
    if isinstance(exc.validation_errors, str):
        return [
            Diagnostic(severity=Severity.ERROR, code="SCHEMA_INVALID_JSON", message=exc.validation_errors)
        ]
    result = []
    for err in exc.validation_errors[:20]:
        code = "SCHEMA_" + "".join(c if c.isalnum() else "_" for c in str(err.get("type", "error")).upper())
        location = ".".join(str(p) for p in err.get("loc", []))
        result.append(
            Diagnostic(
                severity=Severity.ERROR, code=code, message=str(err.get("msg")), location=location or None
            )
        )
    return result


@dataclass
class RepairOutcome(Generic[T]):
    value: T | None
    validation: ValidationResult | None
    attempts: int
    passed: bool
    history: list[list[Diagnostic]] = field(default_factory=list)

    @property
    def diagnostics(self) -> list[Diagnostic]:
        return self.history[-1] if self.history else []


def _render(diagnostics: list[Diagnostic]) -> str:
    return "\n".join(d.render() for d in diagnostics[:30])


class RepairLoop(Generic[T]):
    """Run generation and validator-driven repair for one artifact type."""

    def __init__(
        self,
        llm: LLMClient,
        settings: Settings,
        *,
        run_id: str,
        stage: StageId,
        system: str,
        schema: type[T],
        evaluate: Callable[[T, int], ValidationResult],
        purpose: str = "generation",
        max_output_tokens: int | None = None,
        sections: tuple[tuple[str, str], ...] = (),
    ) -> None:
        self.llm = llm
        self.settings = settings
        self.run_id = run_id
        self.stage = stage
        self.system = system
        self.schema = schema
        self.evaluate = evaluate
        self.purpose = purpose  # ledger/fixture purpose of the first call
        self.max_output_tokens = max_output_tokens  # None: provider default
        self.retry_purpose = "retry" if purpose == "generation" else f"{purpose}_retry"
        self.sections = sections  # named prompt inputs, see CallContext.sections

    def _generate(self, prompt: str, attempt: int, purpose: str) -> tuple[T | None, list[Diagnostic]]:
        try:
            result = self.llm.generate_structured(
                system=self.system,
                prompt=prompt,
                schema=self.schema,
                ctx=CallContext(
                    self.run_id, self.stage, purpose, attempt, self.max_output_tokens, self.sections
                ),
                model=self.settings.main_model(),
            )
            return result.value, []
        except LLMOutputError as exc:
            return None, diagnostics_from_output_error(exc)

    def _patch(
        self, last: T, diagnostics: list[Diagnostic], patches: list[PatchProposal], attempt: int
    ) -> tuple[T | None, list[Diagnostic], PatchProposal | None]:
        document = last.model_dump(mode="json")
        prompt = (
            PATCH_INSTRUCTION + "\n\n"
            f"ARTIFACT (sha256 {sha256_hex(json.dumps(document, sort_keys=True).encode())}):\n"
            f"{json.dumps(document, indent=1)}\n\nDIAGNOSTICS:\n{_render(diagnostics)}\n"
        )
        if patches:
            prompt += "\nPATCHES ALREADY APPLIED IN EARLIER ROUNDS:\n" + "\n".join(
                p.model_dump_json() for p in patches
            )
        try:
            proposal = self.llm.generate_structured(
                system=self.system,
                prompt=prompt,
                schema=PatchProposal,
                ctx=CallContext(
                    self.run_id,
                    self.stage,
                    self.retry_purpose,
                    attempt,
                    self.max_output_tokens,
                    self.sections,
                ),
                model=self.settings.main_model(),
            ).value
        except LLMOutputError as exc:
            return None, diagnostics_from_output_error(exc), None
        try:
            return self.schema.model_validate(apply_patch(document, proposal.operations)), [], proposal
        except ValueError as exc:  # includes pydantic ValidationError
            code = "SCHEMA_PATCH_RESULT" if isinstance(exc, ValidationError) else "PATCH_NOT_APPLICABLE"
            return None, [Diagnostic(severity=Severity.ERROR, code=code, message=str(exc)[:1000])], proposal

    def _full(
        self, original_prompt: str, last: T | None, diagnostics: list[Diagnostic], attempt: int
    ) -> tuple[T | None, list[Diagnostic]]:
        prompt = original_prompt + "\n\n" + FULL_RETRY_HEADER + "\n"
        if last is not None:
            prompt += f"PREVIOUS ATTEMPT:\n{last.model_dump_json(indent=1)}\n"
        prompt += f"DIAGNOSTICS:\n{_render(diagnostics)}\n" + FULL_RETRY_FOOTER
        return self._generate(prompt, attempt, self.retry_purpose)

    def run(self, prompt: str, initial: T | None = None) -> RepairOutcome[T]:
        """Generate (or start from ``initial``), then repair until valid or retries are exhausted."""
        outcome: RepairOutcome[T] = RepairOutcome(value=None, validation=None, attempts=0, passed=False)
        patches: list[PatchProposal] = []
        patch_failures = 0
        last_valid_shape: T | None = None  # last candidate that passed the schema
        validator_errors: list[Diagnostic] = []  # errors the validator reported for it
        candidate, diagnostics = (
            (initial, []) if initial is not None else self._generate(prompt, 1, self.purpose)
        )

        for attempt in range(1, self.settings.max_retries + 2):
            outcome.attempts = attempt
            if candidate is not None:
                last_valid_shape = candidate
                validation = self.evaluate(candidate, attempt)
                outcome.value, outcome.validation = candidate, validation
                diagnostics = validation.diagnostics
                if validation.passed:
                    outcome.passed = True
                    outcome.history.append(diagnostics)
                    return outcome
                validator_errors = validation.errors
                errors = validator_errors
            else:
                # The answer did not even fit the schema (or a patch failed): keep the validator
                # findings of the last well-formed candidate and add the new problem.
                errors = validator_errors + diagnostics
            outcome.history.append(diagnostics)
            if attempt > self.settings.max_retries or any(
                d.code == LLMOutputTruncated.code for d in diagnostics
            ):
                break  # retries exhausted, or truncated: the same budget would truncate again
            use_patch = (
                self.settings.retry_strategy == "patch"
                and last_valid_shape is not None
                and patch_failures < self.settings.patch_failures_before_full
            )
            if use_patch:
                assert last_valid_shape is not None
                candidate, diagnostics, proposal = self._patch(last_valid_shape, errors, patches, attempt + 1)
                if candidate is None:
                    patch_failures += 1
                elif proposal is not None:
                    patches.append(proposal)
            else:
                candidate, diagnostics = self._full(prompt, last_valid_shape, errors, attempt + 1)
        log.info("repair loop exhausted after %d attempts", outcome.attempts)
        return outcome
