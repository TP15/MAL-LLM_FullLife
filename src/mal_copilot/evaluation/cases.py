"""Case registry (FR-1 - FR-6).

A case is a folder ``eval/cases/<case_id>/`` with a ``case.yaml`` and its input and reference
files. Cases are read-only for the tool: they change through the repository, never through the UI.
"""

from __future__ import annotations

import json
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


class CaseSpec(BaseModel):
    """Content of ``case.yaml``."""

    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    kind: CaseKind
    description: str = ""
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

    def files(self) -> list[dict[str, Any]]:
        """Preview of every input and reference file (FR-6): name, role, path, size."""
        out = []
        for role, mapping in (("input", self.spec.inputs), ("reference", self.spec.references)):
            for name, rel in sorted(mapping.items()):
                path = self.path(rel)
                size = (
                    sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
                    if path.is_dir()
                    else (path.stat().st_size if path.exists() else None)
                )
                out.append(
                    {"name": name, "role": role, "path": rel, "size_bytes": size, "dir": path.is_dir()}
                )
        return out

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.spec.title,
            "kind": self.spec.kind,
            "description": self.spec.description,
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
