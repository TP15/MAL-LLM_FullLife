"""Case registry (FR-1 - FR-6).

A case is a folder ``eval/cases/<case_id>/`` with a ``case.yaml`` and its input and reference
files. Cases are read-only for the tool: they change through the repository, never through the UI.
"""

from __future__ import annotations

import io
import json
import zipfile
from functools import cached_property
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

CaseKind = Literal["stage1_requirements", "stage1_reference", "lifecycle"]

#: Default location of the cases (repository root / eval / cases).
DEFAULT_CASES_DIR = Path(__file__).resolve().parents[3] / "eval" / "cases"  # Settings.evaluation_dir()


class Technique(BaseModel):
    model_config = ConfigDict(extra="forbid")

    er_id: str
    attack_id: str
    name: str

    def label(self) -> str:
        """Value of ``[MITRE_TECHNIQUE_ID_AND_NAME]`` in the ExPerT prompts (the actual ATT&CK ID)."""
        return f"{self.attack_id} {self.name}"


class CaseSource(BaseModel):
    """A document a case is based on (shown in the UI, listed in the case README)."""

    model_config = ConfigDict(extra="forbid")

    title: str
    url: str | None = None
    #: case files that were taken from or derived from this source
    files: list[str] = Field(default_factory=list)
    note: str = ""


class CaseSpec(BaseModel):
    """Content of ``case.yaml``."""

    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    kind: CaseKind
    description: str = ""
    #: what the case is for: the question it answers and what makes it hard
    purpose: str = ""
    #: documents the case is based on
    sources: list[CaseSource] = Field(default_factory=list)
    #: one line per input / reference name: what the file is and where it comes from
    file_notes: dict[str, str] = Field(default_factory=dict)
    inputs: dict[str, str]
    references: dict[str, str] = Field(default_factory=dict)
    scorers: list[str] = Field(default_factory=list)
    technique: Technique | None = None
    #: offline answers for the ``fake`` provider (FakeLLMClient layout), relative to the case folder
    fixtures: str = "fixtures"
    #: lifecycle cases: probe file (FR-20) and whether the probes are frozen for the full batch
    probes: str | None = None
    probes_frozen: bool = False
    #: lifecycle cases: names of the analysis-question variants in ``inputs`` (FR-4)
    analysis_variants: list[str] = Field(default_factory=list)


class Case:
    """A case folder: spec plus helpers to read its files."""

    def __init__(self, root: Path, spec: CaseSpec) -> None:
        self.root = root
        self.spec = spec

    @property
    def id(self) -> str:
        return self.spec.id

    def path(self, relative: str) -> Path:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise ValueError(f"{relative!r} is outside case {self.id}")
        return path

    def input_text(self, name: str) -> str:
        return self.path(self.spec.inputs[name]).read_text(encoding="utf-8")

    def reference_path(self, name: str) -> Path:
        return self.path(self.spec.references[name])

    def reference_text(self, name: str) -> str:
        return self.reference_path(name).read_text(encoding="utf-8")

    def fixtures_dir(self) -> str:
        return str(self.path(self.spec.fixtures))

    def has_reference(self, name: str) -> bool:
        return name in self.spec.references and self.reference_path(name).exists()

    @cached_property
    def catalogue(self) -> list[dict[str, Any]]:
        """Requirement catalogue of case R (FR-2)."""
        data: list[dict[str, Any]] = json.loads(self.reference_text("catalogue"))
        return data

    def _entries(self) -> list[tuple[str, str, str]]:
        """(role, name, relative path) of every downloadable file: inputs, references, probes."""
        out = [("input", n, r) for n, r in sorted(self.spec.inputs.items())]
        out += [("reference", n, r) for n, r in sorted(self.spec.references.items())]
        if self.spec.probes:
            out.append(("probes", "probes", self.spec.probes))
        return out

    def files(self) -> list[dict[str, Any]]:
        """Preview of every input, reference and probe file (FR-6): name, role, path, size, note."""
        out = []
        for role, name, rel in self._entries():
            path = self.path(rel)
            size = (
                sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
                if path.is_dir()
                else (path.stat().st_size if path.exists() else None)
            )
            out.append(
                {
                    "name": name,
                    "role": role,
                    "path": rel,
                    "size_bytes": size,
                    "dir": path.is_dir(),
                    "note": self.spec.file_notes.get(name, ""),
                }
            )
        return out

    def file_path(self, name: str) -> Path:
        """Path of a downloadable file or folder by its name (KeyError if the case has none)."""
        for _, entry, rel in self._entries():
            if entry == name:
                return self.path(rel)
        raise KeyError(name)

    def readme(self) -> str:
        """Markdown description of the case, put at the top of the case zip."""
        s = self.spec
        lines = [f"# Case {s.id}: {s.title}", "", f"Kind: {s.kind}", ""]
        if s.purpose:
            lines += ["## Purpose", "", s.purpose.strip(), ""]
        if s.description:
            lines += ["## Description", "", s.description.strip(), ""]
        if s.sources:
            lines += ["## Sources", ""]
            for src in s.sources:
                head = f"- [{src.title}]({src.url})" if src.url else f"- {src.title}"
                tail = f" Files: {', '.join(src.files)}." if src.files else ""
                lines.append(f"{head}. {src.note}{tail}".replace(". .", ".").rstrip())
            lines.append("")
        lines += ["## Files", ""]
        for f in self.files():
            note = f" {f['note']}" if f["note"] else ""
            lines.append(f"- `{f['path']}` ({f['role']}, `{f['name']}`).{note}")
        lines += ["", f"Scorers: {', '.join(s.scorers) or 'none'}.", ""]
        return "\n".join(lines)

    def zip_bytes(self, name: str | None = None) -> bytes:
        """Zip of one folder (``name``) or of the whole case: README, case.yaml, inputs, references,
        probes. Fake-provider fixtures are left out (they are test answers, not documents)."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            if name is None:
                zf.writestr(f"{self.id}/README.md", self.readme())
                zf.write(self.root / "case.yaml", f"{self.id}/case.yaml")
                roots = [self.path(rel) for _, _, rel in self._entries()]
            else:
                roots = [self.file_path(name)]
            seen: set[Path] = set()
            for root in roots:
                paths = sorted(p for p in root.rglob("*") if p.is_file()) if root.is_dir() else [root]
                for p in paths:
                    if p in seen or not p.exists():
                        continue
                    seen.add(p)
                    zf.write(p, f"{self.id}/{p.relative_to(self.root.resolve()).as_posix()}")
        return buf.getvalue()

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.spec.title,
            "kind": self.spec.kind,
            "description": self.spec.description,
            "purpose": self.spec.purpose,
            "sources": [src.model_dump() for src in self.spec.sources],
            "scorers": self.spec.scorers,
            "inputs": sorted(self.spec.inputs),
            "references": sorted(self.spec.references),
            "probes_frozen": self.spec.probes_frozen if self.spec.kind == "lifecycle" else None,
        }


class CaseRegistry:
    def __init__(self, root: Path | str = DEFAULT_CASES_DIR) -> None:
        self.root = Path(root)
        self._cache: dict[str, Case] = {}

    def ids(self) -> list[str]:
        return sorted(p.parent.name for p in self.root.glob("*/case.yaml"))

    def get(self, case_id: str) -> Case:
        if case_id not in self._cache:
            folder = self.root / case_id
            spec_file = folder / "case.yaml"
            if not spec_file.exists():
                raise KeyError(f"unknown case {case_id!r}")
            spec = CaseSpec.model_validate(yaml.safe_load(spec_file.read_text(encoding="utf-8")))
            if spec.id != case_id:
                raise ValueError(f"case.yaml of {case_id} declares id {spec.id!r}")
            self._cache[case_id] = Case(folder, spec)
        return self._cache[case_id]

    def all(self) -> list[Case]:
        return [self.get(i) for i in self.ids()]

    def er2025(self) -> dict[str, Any]:
        """Reference data of ER 2025 (FR-5), read-only."""
        data: dict[str, Any] = json.loads((self.root / "er2025_reference.json").read_text(encoding="utf-8"))
        return data
