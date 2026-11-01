"""WP3: stage-1 copilot (transpiler, validator, repair loop, service)."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from mal_copilot.errors import LLMOutputTruncated
from mal_copilot.lco.models import ArtifactKind, StageId, StageStatus
from mal_copilot.stages.common.retry import PatchOperation, apply_patch
from mal_copilot.stages.stage1_dsl.elements import changed_elements, model_elements
from mal_copilot.stages.stage1_dsl.mal_schema import MALModel
from mal_copilot.stages.stage1_dsl.service import Stage1Service
from mal_copilot.stages.stage1_dsl.transpile import json_to_mal
from mal_copilot.validators.malc import MalcValidator, compile_mal, schema_diagnostics
from tests.conftest import DEMO

LANGUAGE = json.loads((DEMO / "fixtures/dsl/generation/1.json").read_text())


def demo_model() -> MALModel:
    return MALModel.model_validate(LANGUAGE)


def broken_language() -> dict:
    """The demo language with a reference to a field that does not exist."""
    data = json.loads(json.dumps(LANGUAGE))
    data["categories"][0]["assets"][0]["attack_steps"][0]["reaches"] = ["hosts.connect"]
    return data


# ---- transpiler & validator -------------------------------------------------------------------


def test_transpile_matches_golden_and_compiles() -> None:
    source = json_to_mal(demo_model())
    assert source == (DEMO / "expected/language.mal").read_text()
    assert json_to_mal(demo_model()) == source  # deterministic
    result = MalcValidator().validate(source)
    assert result.passed and result.validator == "malc" and result.validator_version.startswith("maltoolbox-")


def test_transpile_escapes_descriptions() -> None:
    data = json.loads(json.dumps(LANGUAGE))
    data["categories"][0]["assets"][0]["description"] = 'a "quoted"\nmulti-line text'
    source = json_to_mal(MALModel.model_validate(data))
    assert "user info: \"a 'quoted' multi-line text\"" in source
    assert MalcValidator().validate(source).passed


def test_syntax_errors_have_line_numbers() -> None:
    _, diagnostics = compile_mal('#id: "x"\n#version: "1.0.0"\ncategory C {\n  asset A {\n    | a ->\n  }\n')
    assert diagnostics and diagnostics[0].code == "MALC_SYNTAX" and diagnostics[0].location.startswith("line")


def test_semantic_errors_are_reported() -> None:
    result = MalcValidator().validate(json_to_mal(MALModel.model_validate(broken_language())))
    assert not result.passed
    assert result.diagnostics[0].code == "MALC_SEMANTIC" and "hosts" in result.diagnostics[0].message


def test_schema_errors_become_diagnostics() -> None:
    with pytest.raises(ValidationError) as exc:
        MALModel.model_validate({"language_id": "x"})
    codes = {d.code for d in schema_diagnostics(exc.value)}
    assert "SCHEMA_MISSING" in codes


# ---- elements -------------------------------------------------------------------------------


def test_model_elements_match_compiled_language() -> None:
    from mal_copilot.stages.common.language import LanguageView

    model = demo_model()
    assert model_elements(model) == LanguageView.from_source(json_to_mal(model)).elements()
    assert {"Machine.login", "Credentials.#mfa", "assoc:CredentialCache"} <= model_elements(model)


def test_changed_elements_detects_additions_and_modifications() -> None:
    old = demo_model()
    data = old.model_dump(mode="json")
    data["categories"][2]["assets"][0]["attack_steps"][1]["ttc"]["parameters"] = [0.9]  # Data.exfiltrate
    data["categories"][2]["assets"][0]["attack_steps"].append(
        {"name": "delete", "step_type": "or", "description": "d", "ttc": None, "reaches": []}
    )
    assert changed_elements(old, MALModel.model_validate(data)) == ["Data.delete", "Data.exfiltrate"]


def test_apply_patch_rejects_invalid_operations() -> None:
    doc = {"a": [1, 2]}
    assert apply_patch(doc, [PatchOperation(op="add", path="/a/-", value_json="3")]) == {"a": [1, 2, 3]}
    with pytest.raises(ValueError):
        apply_patch(doc, [PatchOperation(op="replace", path="/missing/0", value_json="1")])
    with pytest.raises(ValueError):
        apply_patch(doc, [PatchOperation(op="add", path="/a/-", value_json="not json")])


# ---- repair loop through the service ----------------------------------------------------------


def make_service(repo, blobs, fake, settings, **overrides) -> Stage1Service:
    return Stage1Service(repo, blobs, fake, settings.model_copy(update=overrides))


RATIONALE = {
    "decisions": [{"summary": "s", "rationale": "r", "assumptions": [], "elements": ["Machine"]}],
    "open_questions": [{"text": "TTCs are placeholders", "target_stage": "simulation"}],
}
FIX_PATCH = {
    "operations": [
        {
            "op": "replace",
            "path": "/categories/0/assets/0/attack_steps/0/reaches/0",
            "value_json": '"machines.connect"',
        }
    ],
    "explanation": "fix field",
}


def test_success_on_first_attempt(repo, blobs, fake, settings) -> None:
    fake.script = [LANGUAGE, RATIONALE]
    result = make_service(repo, blobs, fake, settings).generate("Phishing scenario")
    lco = repo.get_run(result.run_id)
    assert result.passed and result.attempts == 1 and lco.status(StageId.DSL) == StageStatus.READY_FOR_GATE
    assert lco.user_intent.text == "Phishing scenario"
    assert result.decision_ids == ["D-001"] and result.question_ids == ["Q-001"]
    assert lco.decision("D-001").affected_elements == ["Machine"]


def test_success_after_patch_and_versions_are_chained(repo, blobs, fake, settings) -> None:
    fake.script = [broken_language(), FIX_PATCH, RATIONALE]
    result = make_service(repo, blobs, fake, settings).generate("x")
    lco = repo.get_run(result.run_id)
    sources = [a for a in lco.artifacts if a.kind == ArtifactKind.MAL_SOURCE]
    assert result.passed and result.attempts == 2
    assert [a.version for a in sources] == [1, 2] and sources[1].supersedes == sources[0].artifact_id
    assert not sources[0].validation.passed and sources[1].validation.passed
    assert fake.calls[1].ctx.purpose == "retry" and fake.calls[1].ctx.attempt == 2
    assert "MALC_SEMANTIC" in fake.calls[1].prompt


def test_truncated_answer_stops_the_repair_loop(repo, blobs, fake, settings) -> None:
    fake.script = [LLMOutputTruncated("{", "answer truncated at the output-token budget (65536 tokens)")]
    result = make_service(repo, blobs, fake, settings).generate("x")
    assert not result.passed and len(fake.calls) == 1
    assert [d.code for d in result.diagnostics] == ["LLM_OUTPUT_TRUNCATED"]


def test_language_calls_get_the_language_token_budget(repo, blobs, fake, settings) -> None:
    fake.script = [broken_language(), FIX_PATCH, RATIONALE]
    make_service(repo, blobs, fake, settings, llm_max_output_tokens_language=12345).generate("x")
    generation, repair, rationale = fake.calls[:3]
    assert generation.ctx.max_output_tokens == repair.ctx.max_output_tokens == 12345
    assert rationale.ctx.max_output_tokens is None  # other calls keep the provider default


def test_patch_failures_fall_back_to_full_regeneration(repo, blobs, fake, settings) -> None:
    bad_patch = {"operations": [{"op": "remove", "path": "/nope"}], "explanation": "x"}
    fake.script = [broken_language(), bad_patch, bad_patch, LANGUAGE, RATIONALE]
    result = make_service(repo, blobs, fake, settings).generate("x")
    assert result.passed and result.attempts == 4
    assert [c.schema for c in fake.calls[:4]] == ["MALModel", "PatchProposal", "PatchProposal", "MALModel"]
    assert "PATCH_NOT_APPLICABLE" in fake.calls[2].prompt or "MALC_SEMANTIC" in fake.calls[2].prompt


def test_full_strategy_regenerates(repo, blobs, fake, settings) -> None:
    fake.script = [broken_language(), LANGUAGE, RATIONALE]
    result = make_service(repo, blobs, fake, settings, retry_strategy="full").generate("x")
    assert result.passed and fake.calls[1].schema == "MALModel" and "PREVIOUS ATTEMPT" in fake.calls[1].prompt


def test_exhaustion_leaves_stage_in_progress(repo, blobs, fake, settings) -> None:
    fake.script = [broken_language()] * 4
    result = make_service(repo, blobs, fake, settings, retry_strategy="full", max_retries=3).generate("x")
    assert not result.passed and result.attempts == 4
    assert result.status == StageStatus.IN_PROGRESS and result.diagnostics[0].code == "MALC_SEMANTIC"
    assert repo.get_run(result.run_id).decisions == []


def test_schema_invalid_answer_is_repaired(repo, blobs, fake, settings) -> None:
    fake.script = [{"language_id": "x"}, LANGUAGE, RATIONALE]
    result = make_service(repo, blobs, fake, settings).generate("x")
    assert result.passed and "SCHEMA_" in fake.calls[1].prompt


def test_invented_rationale_elements_are_rejected(repo, blobs, fake, settings) -> None:
    invented = {
        "decisions": [{"summary": "s", "rationale": "r", "elements": ["Router"]}],
        "open_questions": [],
    }
    fixed = {
        "decisions": [{"summary": "s", "rationale": "r", "elements": ["Router", "Network"]}],
        "open_questions": [],
    }
    fake.script = [LANGUAGE, invented, fixed]
    result = make_service(repo, blobs, fake, settings).generate("x")
    assert "RATIONALE_UNKNOWN_ELEMENT" in fake.calls[2].prompt
    assert repo.get_run(result.run_id).decision(result.decision_ids[0]).affected_elements == ["Network"]


def test_refine_computes_affected_elements_from_diff(repo, blobs, fake, settings) -> None:
    fake.script = [LANGUAGE, RATIONALE]
    service = make_service(repo, blobs, fake, settings)
    run_id = service.generate("x").run_id
    fake.script = [
        {
            "operations": [
                {
                    "op": "replace",
                    "path": "/categories/1/assets/0/attack_steps/1/ttc/parameters",
                    "value_json": "[0.2]",
                }
            ],
            "decisions": [{"summary": "Phishing is slower", "rationale": "Training data", "assumptions": []}],
        }
    ]
    result = service.refine(run_id, "Make phishing slower")
    decision = repo.get_run(run_id).decision(result.decision_ids[0])
    assert result.passed and decision.affected_elements == ["User.clickLink"]
    assert decision.origin == "copilot_proposed"
    refine_call = next(c for c in fake.calls if c.ctx.purpose == "refine")
    assert refine_call.ctx.max_output_tokens == settings.llm_max_output_tokens_language


def test_human_edit_drafts_rationale(repo, blobs, fake, settings) -> None:
    fake.script = [LANGUAGE, RATIONALE]
    service = make_service(repo, blobs, fake, settings)
    run_id = service.generate("x").run_id
    edited = demo_model().model_dump(mode="json")
    edited["categories"][2]["assets"][0]["attack_steps"][2]["ttc"] = {
        "distribution": "Enabled",
        "parameters": [],
    }
    fake.script = [{"rationale": "Encryption is assumed by default.", "assumptions": ["policy exists"]}]
    result = service.submit_human_edit(run_id, edited, actor="expert")
    decision = repo.get_run(run_id).decision(result.decision_ids[0])
    assert result.passed and decision.origin == "human_directed" and decision.rationale_drafted_by_llm
    assert decision.affected_elements == ["Data.#encrypted"]
    sources = [a for a in repo.get_run(run_id).artifacts if a.kind == ArtifactKind.MAL_SOURCE]
    assert sources[-1].created_by == "human"


def test_approve_builds_glossary_and_digest(repo, blobs, fake, settings) -> None:
    fake.script = [
        LANGUAGE,
        RATIONALE,
        {
            "intent_summary": "ok",
            "key_decision_ids": ["D-001"],
            "open_question_ids": ["Q-001"],
            "glossary_elements": ["Machine"],
        },
    ]
    service = make_service(repo, blobs, fake, settings)
    run_id = service.generate("x").run_id
    service.approve(run_id, "analyst")
    lco = repo.get_run(run_id)
    assert lco.status(StageId.DSL) == StageStatus.APPROVED
    assert {g.element for g in lco.glossary_for(StageId.DSL)} == model_elements(demo_model())
    assert lco.current_digest(StageId.DSL).key_decision_ids == ["D-001"]


def test_legacy_response_contract(repo, blobs, fake, settings) -> None:
    fake.script = [LANGUAGE, RATIONALE]
    service = make_service(repo, blobs, fake, settings)
    response = service.legacy_response(service.generate("x"))
    assert {"status", "mal_code", "compiler_status", "parsed_json"} <= set(response)
    assert response["status"] == "success" and response["mal_code"].startswith(
        '#id: "org.mal-lang.webshoplang"'
    )
    assert response["compiler_status"] == "Compilation Successful"


def test_legacy_response_reports_compile_errors_like_the_original(repo, blobs, fake, settings) -> None:
    fake.script = [broken_language()] * 4
    service = make_service(repo, blobs, fake, settings, retry_strategy="full")
    response = service.legacy_response(service.generate("x"))
    assert response["status"] == "success"  # a language was generated, as in the original backend
    assert (
        response["compiler_status"].startswith("Compilation Error:")
        and "MALC_SEMANTIC" in response["compiler_status"]
    )
