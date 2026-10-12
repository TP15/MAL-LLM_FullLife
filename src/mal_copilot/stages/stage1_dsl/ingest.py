"""Uploaded documents -> plain text (PDF, DOCX, Markdown/plain text).

Images are not read here: they are described by a vision model and reviewed (D-037,
:mod:`mal_copilot.stages.common.images`).
"""

from __future__ import annotations

import io
from pathlib import PurePath

from mal_copilot.stages.common.images import IMAGE_SUFFIXES

TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".csv", ".json", ".yaml", ".yml", ".mal", ".html"}


def extract_text(filename: str, data: bytes) -> str:
    """Return the text content of an uploaded file. Unknown binary formats raise ``ValueError``."""
    suffix = PurePath(filename).suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    if suffix == ".docx":
        import docx

        document = docx.Document(io.BytesIO(data))
        return "\n".join(p.text for p in document.paragraphs)
    if suffix in TEXT_SUFFIXES or not suffix:
        return data.decode("utf-8", errors="replace")
    raise ValueError(f"unsupported file type: {filename}")


def media_type(filename: str) -> str:
    suffix = PurePath(filename).suffix.lower()
    return {
        ".pdf": "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".json": "application/json",
        ".md": "text/markdown",
        **IMAGE_SUFFIXES,
    }.get(suffix, "text/plain")
