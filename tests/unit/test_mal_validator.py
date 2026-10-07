"""MAL correctness: schema hardening, lint checks, reference-compiler output parsing, CAPEC index."""

from __future__ import annotations

import io
import pickle
import stat
from pathlib import Path

import pytest
from pydantic import ValidationError

from mal_copilot.lco.models import Severity
from mal_copilot.stages.stage1_dsl.mal_schema import AttackStep, TTCDistribution
from mal_copilot.stages.stage1_dsl.rag import _RestrictedUnpickler, load_chunks
from mal_copilot.validators.malc import MalcValidator, compile_mal, lint_language
from tests.conftest import DEMO, ROOT

FIXTURES = Path(__file__).parent / "fixtures" / "malc"

LINT_LANGUAGE = """#id: "org.test.lint"
#version: "1.0.0"
category C1 {
  asset Host {
    | connect -> exploit
    | exploit [Exponential(0.1)]
    # patched -> exploit
  }
  asset Network {
    | access -> hosts.connect
  }
  asset Empty {
  }
}
associations {
  Network [networks] * <-- NetworkAccess --> * [hosts] Host
  Host [owner] * <-- Ownership --> * [owned] Empty
}
"""


# ---- schema hardening -----------------------------------------------------------------------


@pytest.mark.parametrize("name", ["info", "A", "E", "C", "I", "asset", "let", "1st", "two words", "a-b"])
def test_reserved_and_invalid_identifiers_are_rejected(name: str) -> None:
    with pytest.raises(ValidationError):
        AttackStep(name=name, step_type="or", description="d")


@pytest.mark.parametrize("expr", ["access", "hosts.connect", "host.software[Database].read", "a.b*.c"])
def test_valid_step_expressions(expr: str) -> None:
    assert AttackStep(name="s", step_type="or", description="d", reaches=[expr]).reaches == [expr]


@pytest.mark.parametrize("expr", ["x -> y", "a\nb", "a,b", 'a"b', "#x", "{a}"])
def test_step_expressions_cannot_break_mal_syntax(expr: str) -> None:
    with pytest.raises(ValidationError):
        AttackStep(name="s", step_type="or", description="d", reaches=[expr])


@pytest.mark.parametrize(
    ("dist", "params", "ok"),
    [
        ("Exponential", [0.1], True),
        ("Exponential", [], False),
        ("Gamma", [1, 2], True),
        ("HardAndCertain", [], True),
        ("HardAndCertain", [0.1], False),
        ("Binomial", [10], False),
    ],
)
def test_ttc_arity_is_checked_before_compilation(dist: str, params: list[float], ok: bool) -> None:
    if ok:
        TTCDistribution(distribution=dist, parameters=params)  # type: ignore[arg-type]
    else:
        with pytest.raises(ValidationError):
            TTCDistribution(distribution=dist, parameters=params)  # type: ignore[arg-type]


# ---- lint ----------------------------------------------------------------------------------


def test_lint_finds_mal_modelling_problems() -> None:
    spec, errors = compile_mal(LINT_LANGUAGE)
    assert spec is not None and not errors
    found = {(d.code, d.location) for d in lint_language(spec)}
    assert ("MAL_DEFENSE_GUARDS_OR_STEP", "Host.#patched") in found
    assert ("MAL_EMPTY_ASSET", "Empty") in found
    assert ("MAL_UNUSED_ASSOCIATION", "assoc:Ownership") in found
    assert ("MAL_UNUSED_ASSOCIATION", "assoc:NetworkAccess") not in found
    assert all(d.severity == Severity.WARNING for d in lint_language(spec))


def test_demo_language_follows_mal_defense_pattern() -> None:
    result = MalcValidator().validate((DEMO / "expected/language.mal").read_text())
    assert result.passed
    assert {d.code for d in result.diagnostics} == {"MAL_UNUSED_ASSOCIATION"}


# ---- reference compiler output (recorded samples of malc 0.2.0) --------------------------------


def fake_malc(tmp_path: Path, sample: str) -> str:
    """A stand-in executable that replays a recorded malc run."""
    script = tmp_path / "malc"
    rc = (FIXTURES / f"{sample}.rc").read_text().strip()
    script.write_text(f"#!/bin/sh\ncat '{FIXTURES / (sample + '.txt')}' >&2\nexit {rc}\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


@pytest.mark.parametrize(
    ("sample", "code", "severity", "line"),
    [
        ("analyzer_error", "MALC_BINARY", Severity.ERROR, "line 12"),
        ("syntax_error", "MALC_BINARY", Severity.ERROR, "line 7"),
        ("warning", "MALC_BINARY_WARNING", Severity.WARNING, "line 114"),
    ],
)
def test_malc_output_is_parsed(tmp_path: Path, sample: str, code: str, severity: Severity, line: str) -> None:
    diagnostics = MalcValidator(fake_malc(tmp_path, sample))._run_binary("ignored")
    assert [(d.code, d.severity, d.location) for d in diagnostics] == [(code, severity, line)]


def test_reference_compiler_runs_after_mal_toolbox(tmp_path: Path) -> None:
    validator = MalcValidator(fake_malc(tmp_path, "analyzer_error"))
    result = validator.validate((DEMO / "expected/language.mal").read_text())
    assert not result.passed and result.errors[0].code == "MALC_BINARY"


# ---- CAPEC index of the original MAL-LLM ---------------------------------------------------------


def test_original_capec_index_is_readable_without_langchain() -> None:
    chunks = load_chunks(ROOT / "MAL-LLM Backend" / "deployment_folder" / "faiss_index")
    assert len(chunks) == 1499 and chunks[0].startswith("Name: Targeted Malware")


def test_index_loader_refuses_arbitrary_objects() -> None:
    payload = pickle.dumps(Path("/etc/passwd"))
    with pytest.raises(pickle.UnpicklingError):
        _RestrictedUnpickler(io.BytesIO(payload)).load()
