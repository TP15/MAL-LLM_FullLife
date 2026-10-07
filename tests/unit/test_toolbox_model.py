"""WP4b M1: validation of mal-toolbox model files against a language."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest
import yaml

from mal_copilot.lco.models import Severity
from mal_copilot.validators.toolbox_model import ToolboxModelChecker, load_language, parse_model
from tests.conftest import DEMO

# ids of the demo model (cases/demo/expected/instance_model.json)
LAN, ALICE, LAPTOP, DB_SERVER, CRED_ALICE, CRED_ADMIN, CUSTOMER_DB = "0", "1", "2", "3", "4", "5", "6"


@pytest.fixture(scope="module")
def checker() -> ToolboxModelChecker:
    graph, diagnostics = load_language((DEMO / "expected/language.mal").read_bytes(), "language.mal")
    assert graph is not None and not diagnostics
    return ToolboxModelChecker(graph)


@pytest.fixture
def model() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((DEMO / "expected/instance_model.json").read_text())
    return data


def codes(checker: ToolboxModelChecker, data: dict[str, Any]) -> set[tuple[str, str | None]]:
    return {(d.code, d.location) for d in checker.check(data).diagnostics}


def test_demo_model_is_clean_and_yields_an_attack_graph(
    checker: ToolboxModelChecker, model: dict[str, Any]
) -> None:
    result = checker.check(model)
    assert result.passed and result.diagnostics == []
    assert len(result.attack_graph.nodes) == 25
    assert result.asset_names[int(DB_SERVER)] == "db-server"


def test_yaml_and_json_are_read_alike(checker: ToolboxModelChecker, model: dict[str, Any]) -> None:
    from_yaml, _ = parse_model(yaml.safe_dump(model).encode())
    from_json, _ = parse_model(json.dumps(model).encode())
    assert from_yaml == from_json
    assert checker.validate(yaml.safe_dump(model).encode())[0].passed


@pytest.mark.parametrize("content", [b"[1, 2]", b"{unbalanced", b"\xff\xfe"])
def test_unparsable_files(checker: ToolboxModelChecker, content: bytes) -> None:
    result, check = checker.validate(content)
    assert not result.passed and [d.code for d in check.diagnostics] == ["TBX_PARSE"]


def test_faults_mal_toolbox_accepts_silently_are_errors(
    checker: ToolboxModelChecker, model: dict[str, Any]
) -> None:
    model["assets"][DB_SERVER]["type"] = "Machine"  # abstract
    model["assets"][DB_SERVER]["defenses"]["firewall"] = 1.0  # not a defense of Machine
    model["assets"][LAPTOP]["name"] = "alice"  # duplicate name
    model["metadata"]["langVersion"] = "9.9.9"
    found = codes(checker, model)
    assert {
        ("TBX_ABSTRACT_TYPE", "inst:db-server"),
        ("TBX_UNKNOWN_DEFENSE", "inst:db-server"),
        ("TBX_DUPLICATE_NAME", "inst:alice"),
        ("TBX_LANGUAGE_MISMATCH", "metadata"),
    } <= found


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (lambda m: m["assets"][DB_SERVER].update(type="Mainframe"), ("TBX_UNKNOWN_TYPE", "inst:db-server")),
        (
            lambda m: m["assets"][DB_SERVER]["defenses"].update(patched=2),
            ("TBX_DEFENSE_VALUE", "inst:db-server"),
        ),
        (
            lambda m: m["assets"][DB_SERVER]["associated_assets"].update(backups={CUSTOMER_DB: "x"}),
            ("TBX_UNKNOWN_FIELD", "inst:db-server"),
        ),
        (
            lambda m: m["assets"][DB_SERVER]["associated_assets"].update(storedData={"99": "x"}),
            ("TBX_UNKNOWN_ASSET", "inst:db-server"),
        ),
        (
            lambda m: m["assets"][DB_SERVER]["associated_assets"].update(storedData={CRED_ADMIN: "x"}),
            ("TBX_INCOMPATIBLE_ENDPOINT", "inst:db-server"),
        ),
        (
            lambda m: m["assets"][CUSTOMER_DB].pop("associated_assets"),
            ("TBX_FORMAT", f"assets.{CUSTOMER_DB}"),
        ),
        (lambda m: m["assets"].update({"7": "Data"}), ("TBX_FORMAT", "assets.7")),
        (lambda m: m["assets"].update({"x": m["assets"][LAN]}), ("TBX_FORMAT", "assets.x")),
        (lambda m: m.pop("metadata"), ("TBX_FORMAT", "metadata")),
    ],
)
def test_each_error_code(
    checker: ToolboxModelChecker, model: dict[str, Any], mutate: Any, expected: Any
) -> None:
    mutate(model)
    result = checker.check(model)
    assert expected in {(d.code, d.location) for d in result.diagnostics}
    assert not result.passed and result.model is None


def test_multiplicities_count_both_directions(checker: ToolboxModelChecker, model: dict[str, Any]) -> None:
    # Machine [host] 1 <-- DataStorage --> * [storedData] Data: the second host is listed only on its side
    model["assets"][LAPTOP]["associated_assets"]["storedData"] = {CUSTOMER_DB: "customer-db"}
    assert ("TBX_MULTIPLICITY_MAX", "inst:customer-db") in codes(checker, model)


def test_lower_multiplicity_is_checked(checker: ToolboxModelChecker, model: dict[str, Any]) -> None:
    for asset in model["assets"].values():  # remove the only host of customer-db from both ends
        asset["associated_assets"].pop("host", None)
        asset["associated_assets"].pop("storedData", None)
    assert ("TBX_MULTIPLICITY_MIN", "inst:customer-db") in codes(checker, model)


def test_warnings_do_not_fail(checker: ToolboxModelChecker, model: dict[str, Any]) -> None:
    extra = copy.deepcopy(model["assets"][CRED_ALICE])
    extra.update(name="cred-spare", associated_assets={})
    model["assets"]["7"] = extra
    model["attackers"] = {}
    result = checker.check(model)
    assert result.passed and result.attack_graph is not None
    assert {(d.code, d.severity) for d in result.diagnostics} == {
        ("TBX_ISOLATED_ASSET", Severity.WARNING),
        ("TBX_DEPRECATED_ATTACKERS", Severity.WARNING),
    }


def test_language_loading_reports_problems() -> None:
    graph, diagnostics = load_language(b"category {", "broken.mal")
    assert graph is None and diagnostics
    graph, diagnostics = load_language(b"x", "language.txt")
    assert graph is None and diagnostics[0].code == "TBX_LANGUAGE"


def test_mar_archive_round_trip(checker: ToolboxModelChecker, model: dict[str, Any], tmp_path: Any) -> None:
    checker.lg.save_to_file(str(tmp_path / "lang.mar"))
    graph, diagnostics = load_language((tmp_path / "lang.mar").read_bytes(), "lang.mar")
    assert graph is not None and not diagnostics
    assert ToolboxModelChecker(graph).check(model).passed
