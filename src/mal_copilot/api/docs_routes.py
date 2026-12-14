"""Project documentation for the web UI (D-065): every README of the repository and ``docs/``.

``GET /v1/docs`` lists the documents, ``GET /v1/docs/content?path=`` returns one as Markdown. Only
paths from the list are served, so a request cannot read anything else below the documentation root
(``MALC_DOCS_DIR``, default: the repository; the container image copies the files to ``/app/repo-docs``).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from mal_copilot.config import get_settings

#: Folders that never hold project documentation (dependencies, caches, run data).
_SKIP = {".git", ".venv", "node_modules", "out", ".data", "logs", "dist", "test-results", "__pycache__"}

#: Top-level folders left out of the catalog: the original MAL-LLM system is reference only, and its
#: READMEs are a placeholder and a generator template, not documentation of this project (D-065).
_LEGACY = {"MAL-LLM Backend", "MAL-LLM Frontend"}


class DocEntry(BaseModel):
    path: str  # relative to the documentation root, with "/" separators
    title: str  # first Markdown heading, else the file name
    group: str  # "README" or "Documentation"


def _markdown_files(folder: Path, readme_only: bool) -> list[Path]:
    """Markdown files below ``folder``; skipped folders are pruned, never walked (node_modules)."""
    found: list[Path] = []
    for current, dirs, files in os.walk(folder):
        top = Path(current) == folder
        dirs[:] = sorted(
            d for d in dirs if d not in _SKIP and not d.startswith(".") and not (top and d in _LEGACY)
        )
        for name in sorted(files):
            if name == "README.md" or (not readme_only and name.endswith(".md")):
                found.append(Path(current) / name)
    return found


def _title(file: Path) -> str:
    try:
        with file.open(encoding="utf-8") as handle:
            for _, line in zip(range(40), handle, strict=False):
                if line.startswith("# "):
                    return line[2:].strip()
    except OSError:
        pass
    return file.stem


def doc_catalog(root: Path) -> list[DocEntry]:
    """READMEs anywhere below ``root`` and the Markdown files of ``root/docs``, in a stable order."""
    if not root.is_dir():
        return []
    entries: dict[str, DocEntry] = {}
    for file in _markdown_files(root, readme_only=True):
        rel = file.relative_to(root)
        entries[rel.as_posix()] = DocEntry(path=rel.as_posix(), title=_title(file), group="README")
    docs = root / "docs"
    if docs.is_dir():
        for file in _markdown_files(docs, readme_only=False):
            rel = file.relative_to(root)
            if rel.as_posix() not in entries:
                entries[rel.as_posix()] = DocEntry(
                    path=rel.as_posix(), title=_title(file), group="Documentation"
                )
    readmes = sorted((e for e in entries.values() if e.group == "README"), key=_readme_order)
    others = [e for e in entries.values() if e.group != "README"]
    return [*readmes, *others]


def _readme_order(entry: DocEntry) -> tuple[int, str]:
    return (0 if entry.path == "README.md" else 1, entry.path)


def install(app: FastAPI) -> None:
    def root() -> Path:
        return get_settings().documentation_dir()

    @app.get("/v1/docs")
    def list_docs() -> list[dict[str, Any]]:
        return [e.model_dump() for e in doc_catalog(root())]

    @app.get("/v1/docs/content", response_class=PlainTextResponse)
    def get_doc(path: str = Query(..., max_length=300)) -> PlainTextResponse:
        base = root()
        if path not in {e.path for e in doc_catalog(base)}:
            raise HTTPException(status_code=404, detail=f"no document {path!r}")
        text = (base / path).read_text(encoding="utf-8")
        return PlainTextResponse(text, media_type="text/markdown; charset=utf-8")
