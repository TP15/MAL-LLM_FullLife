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
4. **Reference compiler (optional)** - if ``MALC_MALC_PATH`` points to the reference ``malc`` binary
   (https://github.com/mal-lang/malc; v0.2.0 ships in ``MAL-LLM Backend/deployment_folder``), it is
   run as well. Its errors become ``MALC_BINARY`` diagnostics, its warnings ``MALC_BINARY_WARNING``.

If the language compiles, modelling **lint checks** add warnings (they never fail the gate but are
shown to the human reviewer):

* ``MAL_DEFENSE_GUARDS_OR_STEP`` - a defense reaches an OR step. In MAL semantics an enabled
  defense blocks an AND step, but an OR step stays reachable through any other parent, so the
  defense is usually ineffective; the common MAL pattern is ``& step`` with the defense and the
  enabling attack step as parents.
* ``MAL_UNUSED_ASSOCIATION`` - neither field of an association is used in any step expression
  (the reference compiler warns about this as well).
* ``MAL_EMPTY_ASSET`` - a concrete asset has no attack steps or defenses (also inherited).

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
# malc output: "[ANALYZER ERROR] <file.mal:12:10> Field 'hosts' not defined for asset 'Network'"
_MALC_LINE = re.compile(
    r"^\[(?P<phase>[A-Z]+) (?P<level>ERROR|WARNING)\] <[^:>]*:(?P<line>\d+):\d+> (?P<msg>.*)$"
)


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


def _warning(code: str, message: str, location: str | None = None) -> Diagnostic:
    return Diagnostic(severity=Severity.WARNING, code=code, message=message, location=location)


def _fields_used(node: Any, found: set[str]) -> None:
    """Collect association field names referenced anywhere in a compiled step expression."""
    if isinstance(node, dict):
        if node.get("type") == "field" and isinstance(node.get("name"), str):
            found.add(node["name"])
        for value in node.values():
            _fields_used(value, found)
    elif isinstance(node, list):
        for value in node:
            _fields_used(value, found)


def lint_language(spec: dict[str, Any]) -> list[Diagnostic]:
    """MAL modelling checks on a compiled language specification (warnings only)."""
    found: list[Diagnostic] = []
    used: set[str] = set()
    for asset in spec["assets"]:
        _fields_used(asset.get("variables"), used)
        for step in asset["attackSteps"]:
            for key in ("reaches", "requires", "append_reaches", "remove_reaches"):
                _fields_used(step.get(key), used)
    for assoc in spec["associations"]:
        if assoc["leftField"] not in used and assoc["rightField"] not in used:
            found.append(
                _warning(
                    "MAL_UNUSED_ASSOCIATION",
                    f"association {assoc['name']} ({assoc['leftAsset']}.{assoc['rightField']} / "
                    f"{assoc['rightAsset']}.{assoc['leftField']}) is never used in a step expression",
                    f"assoc:{assoc['name']}",
                )
            )

    graph = maltoolbox_modules().LanguageGraph(spec)
    seen: set[str] = set()
    for name, asset in sorted(graph.assets.items()):
        if not asset.is_abstract and not asset.attack_steps:
            found.append(_warning("MAL_EMPTY_ASSET", f"asset {name} has no attack steps or defenses", name))
        for step in asset.attack_steps.values():
            # Report each defense once, at the asset that declares it (subtypes inherit a copy).
            if step.type != "defense" or step.inherits is not None or step.full_name in seen:
                continue
            seen.add(step.full_name)
            for child in step.children:
                if child.type == "or":
                    found.append(
                        _warning(
                            "MAL_DEFENSE_GUARDS_OR_STEP",
                            f"defense {step.full_name} reaches OR step {child.full_name}; an enabled defense "
                            "only blocks AND steps - model the guarded step as '& step' with the defense "
                            "and its enabling attack step as parents",
                            step.full_name.replace(":", ".#"),
                        )
                    )
    return found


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
                    [self.malc_path, str(path), "-o", str(Path(tmp) / "language.mar")],
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_s,
                    cwd=tmp,
                )
            except subprocess.TimeoutExpired:
                return [_error("MALC_BINARY", f"malc timed out after {self.timeout_s}s")]
        found = []
        for line in (proc.stderr + "\n" + proc.stdout).splitlines():
            match = _MALC_LINE.match(line.strip())
            if not match:
                continue
            message = f"{match['phase'].lower()}: {match['msg']}"
            location = f"line {match['line']}"
            if match["level"] == "ERROR":
                found.append(_error("MALC_BINARY", message, location))
            else:
                found.append(_warning("MALC_BINARY_WARNING", message, location))
        if proc.returncode != 0 and not any(d.severity == Severity.ERROR for d in found):
            found.append(_error("MALC_BINARY", (proc.stderr or proc.stdout)[:500] or "malc failed"))
        return found

    def validate(self, source: str) -> ValidationResult:
        spec, diagnostics = compile_mal(source)
        if spec is not None and self.malc_path:
            diagnostics = self._run_binary(source)
        if spec is not None and not any(d.severity == Severity.ERROR for d in diagnostics):
            lint = lint_language(spec)
            if self.malc_path:  # malc reports unused associations itself
                lint = [d for d in lint if d.code != "MAL_UNUSED_ASSOCIATION"]
            diagnostics += lint
        return ValidationResult.from_diagnostics(
            self.name, self.version, sha256_hex(source.encode("utf-8")), diagnostics
        )
