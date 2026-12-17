"""Catalogue of every system prompt and prompt template the tool sends to a model (D-050).

The catalogue reads the prompt constants and prompt files themselves, so it can never drift from what the
copilots, the judges and the historical MAL-LLM baseline actually send. Placeholders stay visible
(``{cap}`` for a configured length cap, ``[MAL_CODE]`` for a value filled in at call time). The exact
prompt of one call, with every placeholder filled and the context of the run assembled, is stored per call
and shown in the token ledger of the run (and for judges in the Judges tab of the evaluation).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from mal_copilot.config import Settings

_BRACES = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
_BRACKETS = re.compile(r"\[([A-Z][A-Z0-9_]+)\]")


def _entry(
    entry_id: str,
    title: str,
    used_for: str,
    text: str,
    *,
    kind: str,
    purposes: list[str],
    stage: str | None,
    source: str,
    note: str = "",
    style: str = "braces",
) -> dict[str, Any]:
    pattern = _BRACES if style == "braces" else _BRACKETS
    placeholders = sorted(set(pattern.findall(text)))
    return {
        "id": entry_id,
        "title": title,
        "used_for": used_for,
        "kind": kind,
        "purposes": purposes,
        "stage": stage,
        "text": text,
        "placeholders": placeholders,
        "source": source,
        "note": note,
    }


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return f"(not available in this deployment: {path.name})"


def prompt_catalog(settings: Settings) -> dict[str, Any]:
    from mal_copilot.lco import digest
    from mal_copilot.stages.common import glossary, images, rationale, retry
    from mal_copilot.stages.stage1_dsl import prompts as s1
    from mal_copilot.stages.stage2_instance import inventory
    from mal_copilot.stages.stage2_instance import service as s2
    from mal_copilot.stages.stage3_sim import service as s3

    caps = settings.caps
    copilots = [
        _entry(
            "stage1.system",
            "Stage 1: language copilot (system prompt)",
            "Generates a MAL language (as JSON, transpiled to .mal by code) from the intent and attachments.",
            s1.SYSTEM_PROMPT,
            kind="system",
            purposes=["generation", "retry"],
            stage="dsl",
            source="src/mal_copilot/stages/stage1_dsl/prompts.py: SYSTEM_PROMPT",
            note="With a base language, the base-language rules below are appended.",
        ),
        _entry(
            "stage1.user",
            "Stage 1: prompt template",
            "The user message of a generation call: the intent, extracted attachment text and retrieved "
            "CAPEC knowledge.",
            s1.USER_PROMPT_TEMPLATE
            + "\n--- {documents} ---"
            + s1.DOCUMENTS_BLOCK
            + "--- {knowledge} ---"
            + s1.KNOWLEDGE_BLOCK,
            kind="template",
            purposes=["generation"],
            stage="dsl",
            source="src/mal_copilot/stages/stage1_dsl/prompts.py: USER_PROMPT_TEMPLATE, DOCUMENTS_BLOCK, "
            "KNOWLEDGE_BLOCK",
        ),
        _entry(
            "stage1.base_language",
            "Stage 1: base-language rules (appended to the system prompt)",
            "Used when the run extends an existing MAL language (GitHub link); {summary} is the summary "
            f"of the base language (at most {settings.base_language_prompt_max_chars} characters).",
            s1.BASE_LANGUAGE_RULES,
            kind="system",
            purposes=["generation", "retry", "refine"],
            stage="dsl",
            source="src/mal_copilot/stages/stage1_dsl/prompts.py: BASE_LANGUAGE_RULES",
        ),
        _entry(
            "stage1.refine",
            "Stage 1: refinement by the language creator (system prompt)",
            "Changes an existing language according to an instruction, as JSON-Patch.",
            s1.REFINE_SYSTEM_PROMPT,
            kind="system",
            purposes=["refine"],
            stage="dsl",
            source="src/mal_copilot/stages/stage1_dsl/prompts.py: REFINE_SYSTEM_PROMPT",
        ),
        _entry(
            "stage2.inventory",
            "Stage 2: component inventory (system prompt)",
            "Extracts the components of the system description with verbatim quotes.",
            inventory.SYSTEM_PROMPT,
            kind="system",
            purposes=["inventory"],
            stage="instance",
            source="src/mal_copilot/stages/stage2_instance/inventory.py: SYSTEM_PROMPT",
        ),
        _entry(
            "stage2.system",
            "Stage 2: instance-model copilot (system prompt)",
            "Builds the instance model from the inventory and the approved language. The user message is the "
            "assembled Tier 0/1/2 context of the run plus the task.",
            s2.SYSTEM_PROMPT,
            kind="system",
            purposes=["generation", "retry", "refine"],
            stage="instance",
            source="src/mal_copilot/stages/stage2_instance/service.py: SYSTEM_PROMPT",
        ),
        _entry(
            "stage3.config",
            "Stage 3: simulation-config copilot (system prompt)",
            "Turns the analyst question into a simulation config (entry points, targets, defense variants).",
            s3.CONFIG_SYSTEM_PROMPT,
            kind="system",
            purposes=["generation", "retry"],
            stage="simulation",
            source="src/mal_copilot/stages/stage3_sim/service.py: CONFIG_SYSTEM_PROMPT",
        ),
        _entry(
            "stage3.report",
            "Stage 3: analyst report (system prompt)",
            "Writes the report; every number is a {{metric:...}} placeholder that code fills in.",
            s3.REPORT_SYSTEM_PROMPT,
            kind="system",
            purposes=["report", "report_retry"],
            stage="simulation",
            source="src/mal_copilot/stages/stage3_sim/service.py: REPORT_SYSTEM_PROMPT",
        ),
    ]
    from mal_copilot.llm.providers.anthropic import SCHEMA_IN_PROMPT_INSTRUCTION

    common = [
        _entry(
            "common.schema_in_prompt",
            "Claude: response schema in the system prompt",
            "Only for Claude, and only when the API rejects a response schema as too large for constrained "
            "decoding: the call is repeated once with this text appended to the system prompt (D-052). The "
            "answer is validated against the schema as usual.",
            SCHEMA_IN_PROMPT_INSTRUCTION,
            kind="instruction",
            purposes=["*"],
            stage=None,
            source="src/mal_copilot/llm/providers/anthropic.py: SCHEMA_IN_PROMPT_INSTRUCTION",
        ),
        _entry(
            "common.retry_patch",
            "Repair: JSON-Patch instruction",
            "Sent after a failed validation with retry strategy 'patch' (MALC_RETRY_STRATEGY), followed "
            "by the artifact and the validator diagnostics. The system prompt stays the one of the stage.",
            retry.PATCH_INSTRUCTION,
            kind="instruction",
            purposes=["retry", "*_retry"],
            stage=None,
            source="src/mal_copilot/stages/common/retry.py: PATCH_INSTRUCTION",
        ),
        _entry(
            "common.retry_full",
            "Repair: full regeneration",
            "Retry strategy 'full': the original prompt, then this header, the previous attempt, the "
            "diagnostics and the closing line.",
            retry.FULL_RETRY_HEADER + "\nPREVIOUS ATTEMPT: ...\nDIAGNOSTICS: ...\n" + retry.FULL_RETRY_FOOTER,
            kind="instruction",
            purposes=["retry", "*_retry"],
            stage=None,
            source="src/mal_copilot/stages/common/retry.py: FULL_RETRY_HEADER, FULL_RETRY_FOOTER",
        ),
        _entry(
            "common.rationale",
            "Design rationale (system prompt)",
            "After every stage: drafts the DesignDecisions and open questions behind the artifact. "
            f"Caps: summary {caps.summary}, rationale {caps.rationale}, "
            f"assumption {caps.assumption} characters.",
            rationale.SYSTEM_PROMPT,
            kind="system",
            purposes=["rationale"],
            stage=None,
            source="src/mal_copilot/stages/common/rationale.py: SYSTEM_PROMPT",
        ),
        _entry(
            "common.rationale_draft",
            "Rationale for a human edit (system prompt)",
            "When a supervisor edits an artifact without giving a reason; the draft is marked as drafted by "
            "the model.",
            rationale.DRAFT_SYSTEM_PROMPT,
            kind="system",
            purposes=["rationale_draft"],
            stage=None,
            source="src/mal_copilot/stages/common/rationale.py: DRAFT_SYSTEM_PROMPT",
        ),
        _entry(
            "common.glossary",
            "Glossary (system prompt)",
            f"Defines elements that have no description (max {caps.glossary_def} characters each).",
            glossary.SYSTEM_PROMPT,
            kind="system",
            purposes=["glossary"],
            stage=None,
            source="src/mal_copilot/stages/common/glossary.py: SYSTEM_PROMPT",
        ),
        _entry(
            "common.digest",
            "StageDigest at the gate (system prompt)",
            "Writes the hand-over digest of an approved stage (Tier 1 context of the next stage).",
            digest.SYSTEM_PROMPT,
            kind="system",
            purposes=["digest"],
            stage=None,
            source="src/mal_copilot/lco/digest.py: SYSTEM_PROMPT",
        ),
        _entry(
            "common.images",
            "Image description (system prompt)",
            "Uploaded images are transcribed to text once; the text then goes into the prompt like any "
            "attachment.",
            images.SYSTEM_PROMPT,
            kind="system",
            purposes=["image_description"],
            stage=None,
            source="src/mal_copilot/stages/common/images.py: SYSTEM_PROMPT",
        ),
    ]

    eval_dir = settings.evaluation_dir()
    prompts_dir = eval_dir / "prompts"
    from mal_copilot.evaluation.baseline import baseline_dir
    from mal_copilot.evaluation.scorers.expert import SYSTEM as EXPERT_SYSTEM

    evaluation = [
        _entry(
            "eval.baseline",
            "Historical MAL-LLM process (ER 2025): system prompt, verbatim",
            "Baseline condition of A-SYN, A-ROLE and A-SEM (D-044, D-079): the prompt of the original "
            "MAL-LLM notebook, unchanged.",
            _read(baseline_dir(eval_dir) / "system_prompt.txt"),
            kind="system",
            purposes=["eval_baseline"],
            stage="dsl",
            source="eval/baselines/mal_llm_2025/system_prompt.txt",
            style="brackets",
        ),
        _entry(
            "eval.requirements.system",
            "Judge: requirements of case R (system prompt)",
            "Each of the three judges checks the 20 requirements of the catalogue against a generated "
            "language.",
            _read(prompts_dir / "requirements" / "system.txt"),
            kind="judge",
            purposes=["eval_judge_requirements"],
            stage=None,
            source="eval/prompts/requirements/system.txt",
            style="brackets",
        ),
        _entry(
            "eval.requirements.prompt",
            "Judge: requirements of case R (prompt template)",
            "[CATALOGUE_JSON] is the requirement catalogue, [MAL_CODE] the language under test.",
            _read(prompts_dir / "requirements" / "prompt.txt"),
            kind="judge",
            purposes=["eval_judge_requirements"],
            stage=None,
            source="eval/prompts/requirements/prompt.txt",
            style="brackets",
        ),
        _entry(
            "eval.expert.system",
            "Judge: ExPerT (system prompt)",
            "System prompt of every ExPerT step; the steps 3a-3d below are the user prompts.",
            EXPERT_SYSTEM,
            kind="judge",
            purposes=["eval_judge_expert"],
            stage=None,
            source="src/mal_copilot/evaluation/scorers/expert.py: SYSTEM",
        ),
    ]
    for step, what in (
        ("3a", "extract the aspects of a language (reference and generated)"),
        ("3b", "match the aspects of the generated language to those of the reference"),
        ("3c", "rate the content alignment of a matched pair"),
        ("3d", "rate the style alignment of a matched pair"),
    ):
        evaluation.append(
            _entry(
                f"eval.expert.{step}",
                f"Judge: ExPerT step {step} (verbatim from ER 2025)",
                f"Step {step}: {what}.",
                _read(prompts_dir / "expert" / f"{step}.txt"),
                kind="judge",
                purposes=["eval_judge_expert"],
                stage=None,
                source=f"eval/prompts/expert/{step}.txt",
                style="brackets",
            )
        )
    return {
        "note": (
            "Templates as stored in the code and the evaluation folder. The exact prompt of a single call, "
            "with all placeholders filled and the run context assembled, is in the token ledger of the run "
            "(View prompt) and, for judges, in the Judges tab of the evaluation."
        ),
        "recording": settings.record_prompts,
        "groups": [
            {
                "id": "copilots",
                "title": "Copilots of the three stages",
                "description": "One system prompt per copilot and task. The user message is the assembled "
                "context of the run (Tier 0/1/2) plus the task.",
                "prompts": copilots,
            },
            {
                "id": "common",
                "title": "Shared steps (repair, rationale, glossary, digest, images)",
                "description": "Calls that every stage makes around its main generation.",
                "prompts": common,
            },
            {
                "id": "evaluation",
                "title": "Evaluation: historical baseline and LLM judges",
                "description": "Prompts of the evaluation module (WP7). Baseline and ExPerT prompts are "
                "verbatim copies of ER 2025 and must not be edited.",
                "prompts": evaluation,
            },
        ],
    }
