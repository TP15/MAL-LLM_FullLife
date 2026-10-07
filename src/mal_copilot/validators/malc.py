"""Stage-1 validator: compile a ``.mal`` language (D-001, D-017).

The validator is independent of the LLM and fully deterministic. It runs four checks, stopping at
the first failing layer:

1. **Syntax** - the tree-sitter MAL grammar shipped with mal-toolbox; every ``ERROR``/``MISSING``
   node becomes a ``MALC_SYNTAX`` diagnostic with its line number. (The mal-toolbox compiler
   itself silently recovers from syntax errors, so this check must run first.)
2. **Semantics** - the mal-toolbox compiler and analyzer (undefined assets/fields/steps, cyclic
   inheritance, invalid distributions, ...): ``MALC_SEMANTIC`` / ``MALC_DISTRIBUTION``.
3. **Language graph** - building a ``LanguageGraph`` from the compiled specification, which is
   exactly what stage 2 and 3 need later: ``MALC_LANGUAGE_GRAPH``.
4. **Official compiler (optional)** - if ``MALC_PATH`` points to the reference ``malc`` binary
   (https://github.com/mal-lang/malc), it is run as well: ``MALC_BINARY``.

Pydantic errors of the JSON intermediate representation are converted into ``SCHEMA_*``
diagnostics by :func:`schema_diagnostics`, so that the retry loop sees one uniform format.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from mal_copilot.lco.models import Diagnostic, Severity, ValidationResult
from mal_copilot.storage.base import sha256_hex
from mal_copilot.validators.maltoolbox_env import maltoolbox_modules

_LINE_RE = re.compile(r"[Ll]ine (\d+)")


def _error(code: str, message: str, location: str | None = None) -> Diagnostic:
    return Diagnostic(severity=Severity.ERROR, code=code, message=message.strip(), location=location)


def syntax_diagnostics(source: str) -> list[Diagnostic]:
    """Tree-sitter syntax check; one diagnostic per ERROR/MISSING node (max. 20)."""
    tree = maltoolbox_modules().PARSER.parse(source.encode("utf-8"))
    if not tree.root_node.has_error:
        return []
    found: list[Diagnostic] = []
    lines = source.splitlines()
    stack = [tree.root_node]
    while stack and len(found) < 20:
        node = stack.pop()
        if node.type == "ERROR" or node.is_missing:
            row = node.start_point[0]
            context = lines[row].strip() if row < len(lines) else ""
            what = f"missing {node.type}" if node.is_missing else "unexpected input"
            found.append(_error("MALC_SYNTAX", f"{what} near '{context[:80]}'", f"line {row + 1}"))
            continue
        stack.extend(reversed(node.children))
    return found or [_error("MALC_SYNTAX", "syntax error")]


def compile_mal(source: str) -> tuple[dict[str, Any] | None, list[Diagnostic]]:
    """Compile ``.mal`` source with mal-toolbox. Returns ``(language_spec | None, diagnostics)``."""
    diagnostics = syntax_diagnostics(source)
    if diagnostics:
        return None, diagnostics
    mt = maltoolbox_modules()
    with tempfile.TemporaryDirectory() as tmp:  # private file per call: no race conditions
        path = Path(tmp) / "language.mal"
        path.write_text(source, encoding="utf-8")
        try:
            spec: dict[str, Any] = mt.MalCompiler().compile(str(path))
        except Exception as exc:  # malAnalyzerException, DistributionsException, ...
            code = "MALC_DISTRIBUTION" if "Distribution" in type(exc).__name__ else "MALC_SEMANTIC"
            match = _LINE_RE.search(str(exc))
            return None, [_error(code, str(exc), f"line {match.group(1)}" if match else None)]
    try:
        mt.LanguageGraph(spec)
    except Exception as exc:
        return None, [_error("MALC_LANGUAGE_GRAPH", f"{type(exc).__name__}: {exc}")]
    return spec, []


def schema_diagnostics(exc: ValidationError) -> list[Diagnostic]:
    """Convert a Pydantic ``ValidationError`` into ``SCHEMA_*`` diagnostics."""
    result = []
    for err in exc.errors():
        code = "SCHEMA_" + re.sub(r"[^A-Z0-9]+", "_", str(err["type"]).upper()).strip("_")
        location = ".".join(str(p) for p in err["loc"])
        result.append(_error(code, err["msg"], location or None))
    return result


class MalcValidator:
    """Deterministic validator for stage-1 artifacts (``.mal`` source)."""

    name = "malc"

    def __init__(self, malc_path: str | None = None, timeout_s: int = 60) -> None:
        self.malc_path = malc_path
        self.timeout_s = timeout_s

    @property
    def version(self) -> str:
        version = f"maltoolbox-{maltoolbox_modules().version}"
        if self.malc_path:
            version += f"+malc:{self._binary_version()}"
        return version

    def _binary_version(self) -> str:
        try:
            out = subprocess.run(
                [self.malc_path or "malc", "--version"], capture_output=True, text=True, timeout=10
            )
            return (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr) else "?"
        except (OSError, subprocess.TimeoutExpired):
            return "unavailable"

    def _run_binary(self, source: str) -> list[Diagnostic]:
        assert self.malc_path
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "language.mal"
            path.write_text(source, encoding="utf-8")
            try:
                proc = subprocess.run(
                    [self.malc_path, str(path)],
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_s,
                    cwd=tmp,
                )
            except subprocess.TimeoutExpired:
                return [_error("MALC_BINARY", f"malc timed out after {self.timeout_s}s")]
        if proc.returncode == 0:
            return []
        found = []
        for line in (proc.stderr or proc.stdout).splitlines():
            if "error" in line.lower():
                match = _LINE_RE.search(line) or re.search(r":(\d+):", line)
                found.append(_error("MALC_BINARY", line, f"line {match.group(1)}" if match else None))
        return found or [_error("MALC_BINARY", (proc.stderr or proc.stdout)[:500] or "malc failed")]

    def validate(self, source: str) -> ValidationResult:
        _, diagnostics = compile_mal(source)
        if not diagnostics and self.malc_path:
            diagnostics = self._run_binary(source)
        return ValidationResult.from_diagnostics(
            self.name, self.version, sha256_hex(source.encode("utf-8")), diagnostics
        )
