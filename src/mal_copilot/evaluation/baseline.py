"""Historical MAL-LLM baseline (D-044, FR-11).

One LLM call with the system prompt and JSON schema of the legacy MAL-LLM (copied verbatim into
``eval/baselines/mal_llm_2025/`` and :mod:`~mal_copilot.evaluation.baseline_legacy`), no retrieval, no
compiler loop, no LCO context. This is a separate runner, not a copilot: it never repairs, never
extracts decisions and never approves. Its result is stored as stage-1 artifacts of an ordinary
evaluation run (``mal_source`` = the legacy transpiler's output; there is no ``mal_json`` version because
the legacy JSON does not follow the copilot schema - the raw answer is in the unit's recording),
validated by the same stage-1 validator as the copilot, so the compiler scorer treats both alike.

The schema goes through :class:`~mal_copilot.llm.base.LLMClient`, i.e. through
``llm/schema_utils.portable_schema`` for every provider (Gemini receives it as ``response_schema``,
Claude and OpenAI through their structured output).
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from mal_copilot.errors import LLMOutputError
from mal_copilot.evaluation import baseline_legacy
from mal_copilot.lco import protocol
from mal_copilot.lco.models import ArtifactKind, StageId, ValidationResult
from mal_copilot.llm.base import CallContext
from mal_copilot.stages.stage1_dsl.service import Stage1Service

PURPOSE = "eval_baseline"


def baseline_dir(eval_dir: Path) -> Path:
    """Legacy prompt folder under the evaluation directory (``MALC_EVAL_DIR`` in the image)."""
    return eval_dir / "baselines" / "mal_llm_2025"


def system_prompt(eval_dir: Path) -> str:
    return _read_prompt(baseline_dir(eval_dir))


@lru_cache
def _read_prompt(directory: Path) -> str:
    return (directory / "system_prompt.txt").read_text(encoding="utf-8")


def prompt_hash(eval_dir: Path) -> str:
    schema = json.dumps(baseline_legacy.MALModel.model_json_schema(), sort_keys=True)
    return hashlib.sha256((system_prompt(eval_dir) + schema).encode()).hexdigest()


@dataclass
class BaselineResult:
    passed: bool
    validation: ValidationResult | None
    message: str = ""


def transpile(answer_json: str, rolefix: bool = False) -> tuple[str, str]:
    """``(model JSON as stored, .mal source)`` of a raw answer - exactly as the legacy pipeline.

    ``rolefix`` (A-ROLE, D-079): the association line of the ER 2025 notebook instead of the deployed
    backend's, i.e. each role name on the side the legacy prompt describes it (``end1_role_name`` = "role used
    from end1 to access end2" ends up next to end2). Everything else is unchanged.
    """
    # answers use the aliases (λ, μ, σ, σ²); the ER 2025 file stores the field names
    model = baseline_legacy.MALModel.model_validate_json(answer_json, by_alias=True, by_name=True)
    data = model.model_dump()
    if rolefix:
        data = rolefix_associations(data)
    return model.model_dump_json(indent=2, by_alias=True), baseline_legacy.json_to_mal(data)


def rolefix_associations(data: dict[str, Any]) -> dict[str, Any]:
    """The notebook's association line (``End1 [end2_role] ... [end1_role] End2``, notebook cell 12) applied
    through the unchanged legacy transpiler by swapping the two role names (D-044, D-079)."""
    fixed = copy.deepcopy(data)
    for assoc in fixed.get("association_definitions") or []:
        assoc["end1_role_name"], assoc["end2_role_name"] = assoc["end2_role_name"], assoc["end1_role_name"]
    return fixed


def run_baseline(
    service: Stage1Service, run_id: str, prompt: str, actor: str, rolefix: bool = False
) -> BaselineResult:
    """Generate once with the legacy prompt and schema; store and validate the result.

    ``rolefix``: pipeline ``baseline_rolefix`` (A-ROLE) - same call, notebook association line.
    """
    service.ensure_started(run_id, actor)
    settings = service.settings
    try:
        answer = service.llm.generate_structured(
            system=system_prompt(settings.evaluation_dir()),
            prompt=prompt,
            schema=baseline_legacy.MALModel,
            ctx=CallContext(run_id, StageId.DSL, PURPOSE, 1, settings.llm_max_output_tokens_language),
            model=settings.main_model(),
        )
    except LLMOutputError as exc:
        return BaselineResult(False, None, f"answer does not match the legacy schema: {str(exc)[:300]}")
    _, source = transpile(answer.raw_text, rolefix)  # the raw JSON answer is kept in the unit's recording
    repo, blobs = service.repo, service.blobs
    artifact = protocol.register_artifact(
        repo,
        blobs,
        run_id,
        StageId.DSL,
        ArtifactKind.MAL_SOURCE,
        source.encode(),
        "text/x-mal",
        "mal",
        "copilot",
    )
    result = service.validator.validate(source)
    protocol.record_validation(repo, run_id, artifact.artifact_id, result)
    return BaselineResult(result.passed, result)
