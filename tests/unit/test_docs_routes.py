"""Documentation page of the UI (D-065): READMEs and docs/, only listed files are served."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mal_copilot.api.app import create_app
from mal_copilot.api.docs_routes import doc_catalog
from mal_copilot.config import get_settings
from mal_copilot.pipeline import build_copilots
from tests.unit.test_e2e_and_api import demo_settings


def _tree(root: Path) -> None:
    (root / "docs" / "notes").mkdir(parents=True)
    (root / "frontend" / "node_modules" / "pkg").mkdir(parents=True)
    (root / ".venv").mkdir()
    (root / "README.md").write_text("# Project\n\ntext\n")
    (root / "frontend" / "README.md").write_text("# Web UI\n")
    (root / "frontend" / "node_modules" / "pkg" / "README.md").write_text("# dependency\n")
    (root / ".venv" / "README.md").write_text("# venv\n")
    (root / "docs" / "architecture.md").write_text("intro without heading\n")
    (root / "docs" / "notes" / "engine.md").write_text("# Engine\n")
    (root / "docs" / "picture.png").write_bytes(b"\x89PNG")
    (root / "secret.md").write_text("# not documentation\n")
    (root / "MAL-LLM Frontend").mkdir()
    (root / "MAL-LLM Frontend" / "README.md").write_text("# Welcome to your project\n")


def test_catalog_lists_readmes_first_and_skips_dependencies_and_legacy(tmp_path: Path) -> None:
    _tree(tmp_path)
    entries = doc_catalog(tmp_path)
    assert [(e.group, e.path, e.title) for e in entries] == [
        ("README", "README.md", "Project"),
        ("README", "frontend/README.md", "Web UI"),
        ("Documentation", "docs/architecture.md", "architecture"),
        ("Documentation", "docs/notes/engine.md", "Engine"),
    ]
    assert doc_catalog(tmp_path / "missing") == []


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    docs = tmp_path / "repo"
    docs.mkdir()
    _tree(docs)
    monkeypatch.setenv("MALC_DOCS_DIR", str(docs))
    get_settings.cache_clear()
    copilots = build_copilots(demo_settings(tmp_path / "data"))
    yield TestClient(create_app(lambda: copilots))
    get_settings.cache_clear()


def test_docs_endpoints_serve_only_listed_files(client: TestClient) -> None:
    listed = client.get("/v1/docs").json()
    assert [d["path"] for d in listed][:2] == ["README.md", "frontend/README.md"]
    page = client.get("/v1/docs/content", params={"path": "docs/notes/engine.md"})
    assert page.status_code == 200
    assert page.text == "# Engine\n"
    assert page.headers["content-type"].startswith("text/markdown")
    for path in ["secret.md", "../README.md", "/etc/passwd", "frontend/node_modules/pkg/README.md"]:
        response = client.get("/v1/docs/content", params={"path": path})
        assert response.status_code == 404
        assert response.json()["code"] == "NOT_FOUND"
