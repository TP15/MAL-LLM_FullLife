"""WP4: stage-2 copilot (language view, dynamic schema, conformance checker, service)."""

from __future__ import annotations

import json
import typing

import pytest

from mal_copilot.lco.models import ArtifactKind, Severity, StageId, StageStatus
from mal_copilot.stages.common.language import LanguageView
from mal_copilot.stages.stage1_dsl.mal_schema import MALModel
from mal_copilot.stages.stage1_dsl.service import Stage1Service
from mal_copilot.stages.stage1_dsl.transpile import json_to_mal
from mal_copilot.stages.stage2_instance.convert import attack_graph, from_toolbox_dict, to_toolbox_json
from mal_copilot.stages.stage2_instance.dynamic_schema import build_instance_schema
from mal_copilot.stages.stage2_instance.models import Component, Gap, GapReport, InstanceSpec
from mal_copilot.stages.stage2_instance.service import Stage2Service, changed_instance_elements
from mal_copilot.validators.conformance import ConformanceChecker
from tests.conftest import DEMO

FIX = DEMO / "fixtures"
LANGUAGE = json.loads((FIX / "dsl/generation/1.json").read_text())
PROPOSAL = json.loads((FIX / "instance/generation/1.json").read_text())
INVENTORY = json.loads((FIX / "instance/inventory/1.json").read_text())


@pytest.fixture(scope="module")
def view() -> LanguageView:
    return LanguageView.from_source(json_to_mal(MALModel.model_validate(LANGUAGE)))


def demo_spec() -> InstanceSpec:
    return InstanceSpec(assets=PROPOSAL["assets"], links=PROPOSAL["links"])


def demo_report() -> GapReport:
    return GapReport(
        inventory=[Component(**c) for c in INVENTORY["components"]], gaps=[Gap(**g) for g in PROPOSAL["gaps"]]
    )


# ---- language view & schema -------------------------------------------------------------------


def test_language_view_resolves_inheritance(view: LanguageView) -> None:
    db = view.types["DatabaseServer"]
    assert db.parent == "Machine" and db.ancestors == ["Machine"]
    assert {"connect", "login", "authenticate", "compromise"} <= set(db.steps)
    assert set(db.defenses) == {"patched"}
    assert db.fields["storedData"].target_type == "Data" and db.fields["storedData"].reverse == "host"
    assert view.types["Data"].fields["host"].minimum == 1 and view.types["Data"].fields["host"].maximum == 1
    assert "Machine" not in view.concrete_types and view.is_subtype("Workstation", "Machine")
    assert view.declaring_type("Workstation", "compromise") == "Machine"


def test_dynamic_schema_literals_equal_language_sets(view: LanguageView) -> None:
    schema = build_instance_schema(view)
    asset = typing.get_args(schema.model_fields["assets"].annotation)[0]
    link = typing.get_args(schema.model_fields["links"].annotation)[0]
    assert set(typing.get_args(asset.model_fields["type"].annotation)) == set(view.concrete_types)
    assert set(typing.get_args(link.model_fields["field"].annotation)) == set(view.all_field_names)


def test_different_languages_give_different_schemas(view: LanguageView) -> None:
    other = LanguageView.from_source(
        '#id: "o"\n#version: "1.0.0"\ncategory C {\n  asset Router {\n    | own\n  }\n}\nassociations {\n}\n'
    )
    a = build_instance_schema(view).model_json_schema()
    b = build_instance_schema(other).model_json_schema()
    assert a != b and "Router" in json.dumps(b) and "Router" not in json.dumps(a)


# ---- conversion -------------------------------------------------------------------------------


def test_toolbox_round_trip_and_attack_graph(view: LanguageView) -> None:
    spec = demo_spec()
    data = json.loads(to_toolbox_json(spec, view))
    assert data["metadata"]["langID"] == "org.mal-lang.webshoplang"
    back = from_toolbox_dict(data, view)
    assert {a.id for a in back.assets} == {a.id for a in spec.assets}
    assert len(back.links) == len(spec.links)
    assert json.loads(to_toolbox_json(back, view)) == data  # stable under round trip
    assert len(attack_graph(spec, view).nodes) > 20


# ---- conformance checker: one case per diagnostic code -------------------------------------------


def test_valid_demo_model_has_no_diagnostics(view: LanguageView) -> None:
    diagnostics = ConformanceChecker(view).check(demo_spec(), demo_report())
    assert [d for d in diagnostics if d.severity == Severity.ERROR] == []


def mutate(change) -> InstanceSpec:  # type: ignore[no-untyped-def]
    data = json.loads(json.dumps({"assets": PROPOSAL["assets"], "links": PROPOSAL["links"]}))
    change(data)
    return InstanceSpec.model_validate(data)


CASES = {
    "CONF_INVALID_ID": lambda d: d["assets"][0].update(id="Office LAN"),
    "CONF_DUPLICATE_ID": lambda d: d["assets"].append(dict(d["assets"][0])),
    "CONF_UNKNOWN_TYPE": lambda d: d["assets"][0].update(type="Router"),
    "CONF_ABSTRACT_TYPE": lambda d: d["assets"][2].update(type="Machine"),
    "CONF_UNKNOWN_DEFENSE": lambda d: d["assets"][1]["defenses"].append({"name": "mfa", "enabled": True}),
    "CONF_UNKNOWN_ASSET": lambda d: d["links"].append(
        {"source_id": "office-lan", "field": "machines", "target_id": "ghost"}
    ),
    "CONF_UNKNOWN_FIELD": lambda d: d["links"].append(
        {"source_id": "alice", "field": "machines", "target_id": "db-server"}
    ),
    "CONF_INCOMPATIBLE_ENDPOINT": lambda d: d["links"].append(
        {"source_id": "office-lan", "field": "machines", "target_id": "alice"}
    ),
    "CONF_MULTIPLICITY_MAX": lambda d: d["links"].append(
        {"source_id": "laptop-alice", "field": "storedData", "target_id": "customer-db"}
    ),
    "CONF_MULTIPLICITY_MIN": lambda d: d["links"].pop(),  # customer-db loses its host
}


@pytest.mark.parametrize("code", sorted(CASES))
def test_each_conformance_code(view: LanguageView, code: str) -> None:
    codes = {d.code for d in ConformanceChecker(view).check(mutate(CASES[code]))}
    assert code in codes


def test_isolated_asset_warning(view: LanguageView) -> None:
    spec = mutate(
        lambda d: d["assets"].append(
            {"id": "spare", "name": "Spare", "type": "Server", "source_component": "c-x", "defenses": []}
        )
    )
    found = [d for d in ConformanceChecker(view).check(spec) if d.code == "CONF_ISOLATED_ASSET"]
    assert found and found[0].severity == Severity.WARNING


def test_coverage_unmapped(view: LanguageView) -> None:
    report = demo_report()
    report.gaps = []
    codes = {d.code for d in ConformanceChecker(view).check(demo_spec(), report)}
    assert "COVERAGE_UNMAPPED" in codes


def test_changed_instance_elements() -> None:
    old = demo_spec()
    new = mutate(lambda d: d["assets"][3]["defenses"][0].update(enabled=True))
    assert changed_instance_elements(old, new) == ["inst:db-server"]


# ---- service ----------------------------------------------------------------------------------


@pytest.fixture
def approved_language_run(repo, blobs, fake, settings) -> str:
    fake.fixtures_dir = FIX
    stage1 = Stage1Service(repo, blobs, fake, settings)
    run_id = stage1.generate("CTI").run_id
    stage1.approve(run_id, "analyst")
    return run_id


def test_stage2_requires_approved_language(repo, blobs, fake, settings, run_id) -> None:
    from mal_copilot.errors import InvalidTransition

    with pytest.raises(InvalidTransition):
        Stage2Service(repo, blobs, fake, settings).generate(run_id, "desc")


def test_stage2_end_to_end_with_gap(repo, blobs, fake, settings, approved_language_run) -> None:
    run_id = approved_language_run
    service = Stage2Service(repo, blobs, fake, settings)
    description = (DEMO / "system.md").read_text()
    result = service.generate(run_id, description)
    lco = repo.get_run(run_id)
    assert result.passed and lco.status(StageId.INSTANCE) == StageStatus.READY_FOR_GATE
    gap_question = lco.open_questions[-1]
    assert gap_question.target_stage == StageId.SIMULATION and "payment provider" in gap_question.text
    mapping = lco.decision(result.decision_ids[0])
    assert mapping.affected_elements == ["Workstation", "inst:laptop-alice"]
    context_prompt = fake.calls[-1].prompt
    assert "=== artifact:dsl ===" in context_prompt and "=== digest:dsl ===" in context_prompt
    service.approve(run_id, "analyst")
    assert {g.element for g in repo.get_run(run_id).glossary_for(StageId.INSTANCE)} >= {"inst:db-server"}
    assert lco.latest_artifact(StageId.INSTANCE, ArtifactKind.GAP_REPORT) is not None


def test_stage2_repairs_nonconformant_proposal(repo, blobs, fake, settings, approved_language_run) -> None:
    run_id = approved_language_run
    bad = json.loads(json.dumps(PROPOSAL))
    bad["links"].append({"source_id": "office-lan", "field": "machines", "target_id": "alice"})
    fix = {"operations": [{"op": "remove", "path": f"/links/{len(bad['links']) - 1}"}], "explanation": "x"}
    fake.fixtures_dir = None
    fake.script = [INVENTORY, bad, fix]
    result = Stage2Service(repo, blobs, fake, settings).generate(run_id, (DEMO / "system.md").read_text())
    assert result.passed and result.attempts == 2 and "CONF_INCOMPATIBLE_ENDPOINT" in fake.calls[-1].prompt


def test_inventory_quotes_must_be_verbatim(repo, blobs, fake, settings, approved_language_run) -> None:
    bad = json.loads(json.dumps(INVENTORY))
    bad["components"][0]["source_quote"] = "this text is not in the description"
    fake.fixtures_dir = None
    fake.script = [bad, INVENTORY, PROPOSAL]
    result = Stage2Service(repo, blobs, fake, settings).generate(
        approved_language_run, (DEMO / "system.md").read_text()
    )
    assert result.passed and "does not occur verbatim" in fake.calls[-2].prompt


def test_inventory_quote_with_markup_is_stored_as_the_description_text(fake, settings) -> None:
    from mal_copilot.stages.stage2_instance.inventory import extract_inventory

    loose = json.loads(json.dumps(INVENTORY))
    loose["components"][0]["source_quote"] = "**Office  Network** (Office LAN)"  # markup, case, spaces
    fake.fixtures_dir = None
    fake.script = [loose]
    inventory = extract_inventory(fake, settings, run_id="r", description=(DEMO / "system.md").read_text())
    assert inventory.components[0].source_quote == "office network (office LAN)"
    assert len(fake.calls) == 1  # accepted without a retry
