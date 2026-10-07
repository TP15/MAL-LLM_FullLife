"""Agreement between the stage-1 validator (mal-toolbox) and the reference compiler malc 0.2.0.

Uses the malc binary of the original MAL-LLM backend (``MAL-LLM Backend/deployment_folder/malc``)
or ``MALC_MALC_PATH``. Each case mutates the demo language in a way an LLM might and checks that
both compilers reach the same verdict - and that the schema rejects what only malc would reject.
Run with ``uv run pytest -m integration tests/integration/test_compiler_agreement.py``.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import stat
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import ValidationError

from mal_copilot.stages.stage1_dsl.mal_schema import MALModel
from mal_copilot.stages.stage1_dsl.transpile import json_to_mal
from mal_copilot.validators.malc import compile_mal
from tests.conftest import DEMO, ROOT

pytestmark = pytest.mark.integration
BUNDLED = ROOT / "MAL-LLM Backend" / "deployment_folder" / "malc"
BASE = json.loads((DEMO / "fixtures/dsl/generation/1.json").read_text())


@pytest.fixture(scope="module")
def malc(tmp_path_factory: pytest.TempPathFactory) -> str:
    path = os.getenv("MALC_MALC_PATH")
    if path:
        return path
    if not BUNDLED.exists():
        pytest.skip("no malc binary available")
    copy_path = tmp_path_factory.mktemp("malc") / "malc"
    shutil.copy(BUNDLED, copy_path)
    copy_path.chmod(copy_path.stat().st_mode | stat.S_IEXEC)
    return str(copy_path)


def asset(d: dict, name: str) -> dict:
    return next(a for c in d["categories"] for a in c["assets"] if a["name"] == name)


def step(d: dict, a: str, s: str) -> dict:
    return next(x for x in asset(d, a)["attack_steps"] if x["name"] == s)


CASES: dict[str, Callable[[dict], object]] = {
    "valid": lambda d: None,
    "duplicate_asset": lambda d: d["categories"][0]["assets"].append(copy.deepcopy(asset(d, "Network"))),
    "duplicate_step": lambda d: asset(d, "Network")["attack_steps"].append(
        copy.deepcopy(asset(d, "Network")["attack_steps"][0])
    ),
    "reach_unknown_step": lambda d: step(d, "Network", "access")["reaches"].__setitem__(0, "machines.read"),
    "extends_unknown": lambda d: asset(d, "Server").__setitem__("extends", "Computer"),
    "exponential_zero": lambda d: step(d, "User", "clickLink")["ttc"].__setitem__("parameters", [0]),
    "bernoulli_above_one": lambda d: step(d, "User", "clickLink").__setitem__(
        "ttc", {"distribution": "Bernoulli", "parameters": [1.5]}
    ),
    "association_unknown_asset": lambda d: d["associations"][0].__setitem__("right_asset", "Router"),
    "duplicate_field": lambda d: d["associations"].append({**d["associations"][0], "name": "NetworkAccess2"}),
    "defense_with_exponential": lambda d: step(d, "Machine", "patched").__setitem__(
        "ttc", {"distribution": "Exponential", "parameters": [0.1]}
    ),
    "inheritance_cycle": lambda d: asset(d, "Machine").__setitem__("extends", "Server"),
    "multi_hop_reach": lambda d: step(d, "Network", "access")["reaches"].append("machines.storedData.read"),
    "subtype_reach": lambda d: step(d, "Network", "access")["reaches"].append("machines[Server].connect"),
}


def malc_accepts(malc: str, source: str, tmp_path: Path) -> bool:
    (tmp_path / "l.mal").write_text(source)
    proc = subprocess.run([malc, "l.mal", "-o", "l.mar"], cwd=tmp_path, capture_output=True, text=True)
    return proc.returncode == 0


@pytest.mark.parametrize("case", sorted(CASES))
def test_both_compilers_agree(malc: str, case: str, tmp_path: Path) -> None:
    data = copy.deepcopy(BASE)
    CASES[case](data)
    source = json_to_mal(MALModel.model_validate(data))
    _, diagnostics = compile_mal(source)
    assert (not diagnostics) == malc_accepts(malc, source, tmp_path)


@pytest.mark.parametrize("reserved", ["info", "A", "E", "let"])
def test_words_only_malc_rejects_are_stopped_by_the_schema(malc: str, reserved: str, tmp_path: Path) -> None:
    data = copy.deepcopy(BASE)
    step(data, "Network", "access")["name"] = reserved
    with pytest.raises(ValidationError):
        MALModel.model_validate(data)
    # Without the schema check mal-toolbox would accept 'info' while malc rejects it:
    source = json_to_mal(MALModel.model_validate(BASE)).replace("| access", f"| {reserved}", 1)
    assert not malc_accepts(malc, source, tmp_path)
