"""Compiler scorer (FR-19): validator diagnostics of the final language, attempts and size."""

from __future__ import annotations

from mal_copilot.evaluation.language import language_size
from mal_copilot.evaluation.scorers.base import JudgeSession, ScoreOutput, Scorer, ScoringEnv, Target
from mal_copilot.lco.models import Severity, ValidationResult
from mal_copilot.validators.malc import MalcValidator

#: Diagnostic codes of the syntax check (tree-sitter / parser); other errors are compile errors.
SYNTAX_CODES = {"MALC_SYNTAX"}


def count(result: ValidationResult) -> dict[str, int]:
    errors = [d for d in result.diagnostics if d.severity == Severity.ERROR]
    syntax = sum(1 for d in errors if d.code in SYNTAX_CODES)
    return {
        "errors": len(errors),
        "syntax_errors": syntax,
        "compile_errors": len(errors) - syntax,
        "warnings": sum(1 for d in result.diagnostics if d.severity == Severity.WARNING),
    }


class CompilerScorer(Scorer):
    name = "compiler"

    def score(self, target: Target, env: ScoringEnv, judge: JudgeSession | None) -> ScoreOutput:
        out = ScoreOutput()
        if target.source is None:
            out.values = {"produced": False, "passed": False}
            return out
        versions = target.dsl_versions()
        final = versions[-1].validation if versions else None
        if final is None:  # stored reference artefact (or a version that was never validated)
            final = MalcValidator(env.settings.malc_path, env.settings.malc_timeout_s).validate(target.source)
        out.values = {"produced": True, "passed": final.passed, "validator": final.validator_version}
        out.values |= count(final)
        if versions:
            first = versions[0].validation
            out.values["first_attempt_passed"] = bool(first and first.passed)
            out.values["attempts"] = len(versions)
            out.values["first_passing_attempt"] = next(
                (i for i, a in enumerate(versions, 1) if a.validation and a.validation.passed), None
            )
        out.values |= language_size(target.source)
        return out
