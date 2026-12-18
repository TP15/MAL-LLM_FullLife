"""The commit reconstruction tool of D-082 (deterministic: git show + sha256)."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

from mal_copilot.evaluation.provenance import prompt_hashes

REPO = Path(__file__).resolve().parents[2]


def _tool():
    spec = importlib.util.spec_from_file_location(
        "match_manifest_commit", REPO / "eval/tools/match_manifest_commit.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _head() -> str | None:
    out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True, check=False)
    return out.stdout.strip() if out.returncode == 0 else None


def _clean(paths: list[str]) -> bool:
    out = subprocess.run(
        ["git", "status", "--porcelain", "--", *paths], cwd=REPO, capture_output=True, text=True
    )
    return out.returncode == 0 and not out.stdout.strip()


def test_checkout_hashes_match_head_and_a_changed_hash_does_not():
    head = _head()
    if head is None or not _clean(
        ["src/mal_copilot/stages", "src/mal_copilot/lco", "eval/prompts", "eval/baselines"]
    ):
        pytest.skip("needs a git checkout whose hashed files are committed")
    tool = _tool()
    hashes = prompt_hashes(REPO / "eval")
    assert tool.mismatches(head, hashes) == []
    key = "eval/prompts/requirements/prompt.txt"
    assert tool.mismatches(head, hashes | {key: "0" * 64}) == [key]
    assert tool.mismatches(head, {"stages/does_not_exist.py": "0" * 64}) == ["stages/does_not_exist.py"]


def test_manifest_keys_map_to_repository_paths():
    tool = _tool()
    assert tool._path_of("eval/prompts/expert/3a.txt") == "eval/prompts/expert/3a.txt"
    assert tool._path_of("stages/stage1_dsl/prompts.py") == "src/mal_copilot/stages/stage1_dsl/prompts.py"
    assert tool._path_of("lco/digest.py") == "src/mal_copilot/lco/digest.py"
