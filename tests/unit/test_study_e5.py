"""Replay of user study E5 (WP7 M23, D-055): fixture rounds and every covered intervention path."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from mal_copilot.lco.models import StageId
from mal_copilot.llm.base import CallContext
from mal_copilot.llm.fake import FakeLLMClient, fixture_path

ROOT = Path(__file__).resolve().parents[2]
STUDY = ROOT / "eval" / "study" / "E5"


def test_rounds_pick_the_highest_existing_round(tmp_path: Path) -> None:
    folder = tmp_path / "instance" / "generation"
    folder.mkdir(parents=True)
    for name in ("1.json", "1.r2.json"):
        (folder / name).write_text(json.dumps({"name": name}))
    ctx = CallContext("run", StageId.INSTANCE, "generation", 1)
    assert fixture_path(tmp_path, ctx, True).name == "1.json"
    assert fixture_path(tmp_path, ctx, True, round_=2).name == "1.r2.json"
    assert fixture_path(tmp_path, ctx, True, round_=5).name == "1.r2.json"  # later rounds keep the last one

    seen = {"n": 0}
    client = FakeLLMClient(fixtures_dir=tmp_path, earlier_calls=lambda _ctx: seen["n"])
    assert client._next(ctx, True) == json.dumps({"name": "1.json"})
    seen["n"] = 1
    assert client._next(ctx, True) == json.dumps({"name": "1.r2.json"})


def test_a_round_with_a_condition_answers_only_when_it_holds(tmp_path: Path) -> None:
    """D-058: the corrected round needs a current artifact and a request naming the fault (or a fixed one)."""
    folder = tmp_path / "instance" / "generation"
    folder.mkdir(parents=True)
    for name in ("1.json", "1.r2.json"):
        (folder / name).write_text(json.dumps({"name": name}))
    when = {"current": {"fixed": "protected=false"}, "instruction": {"pattern": "(?i)feature"}}
    (folder / "1.r2.when.json").write_text(json.dumps(when))

    def pick(current: str | None = None, instruction: str | None = None) -> str:
        sections = tuple(
            (k, v) for k, v in (("current", current), ("instruction", instruction)) if v is not None
        )
        ctx = CallContext("run", StageId.INSTANCE, "generation", 1, sections=sections)
        return fixture_path(tmp_path, ctx, True, round_=3).name

    assert pick() == "1.json"
    assert pick(instruction="feature branches") == "1.json"  # a regeneration: no current artifact
    assert pick("protected=true", "Add a server.") == "1.json"
    assert pick("protected=true", "Feature branches are open.") == "1.r2.json"
    assert pick("protected=false", "Add a server.") == "1.r2.json"  # a correction is never undone


def test_every_study_path_replays(capsys) -> None:
    spec = importlib.util.spec_from_file_location("check_replay", STUDY / "check_replay.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main() == 0, capsys.readouterr().out


def test_l3_is_unchanged_by_the_study() -> None:
    l3 = json.loads((ROOT / "eval/cases/L3/fixtures/instance/generation/1.json").read_text())
    feature = next(a for a in l3["assets"] if a["id"] == "feature-branches")
    assert feature["defenses"] == [{"name": "branchProtection", "enabled": False}]
    assert not (ROOT / "eval/cases/L3/fixtures/instance/generation/1.r2.json").exists()
