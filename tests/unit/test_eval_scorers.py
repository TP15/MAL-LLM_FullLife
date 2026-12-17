"""WP7 M5: scorers, judge matrix and agreement (NFR-7), offline."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mal_copilot.evaluation.cases import CaseRegistry
from mal_copilot.evaluation.experiments import ExperimentEngine
from mal_copilot.evaluation.judges import (
    JudgeCaller,
    RequirementsAnswer,
    RequirementVerdict,
    agreement,
    matrix_value,
)
from mal_copilot.evaluation.metrics import krippendorff_alpha, prf
from mal_copilot.evaluation.models import Unit
from mal_copilot.evaluation.scorers import SCORERS, JudgeSession, ScoreOutput, ScoringEnv, Target
from mal_copilot.evaluation.scorers.requirements import quote_occurs, strict_ok
from mal_copilot.evaluation.scoring import current_records
from mal_copilot.evaluation.store import EvalStore, MemoryKV
from mal_copilot.llm.base import LLMUsage, StructuredResult

ROOT = Path(__file__).resolve().parents[2]
CASES = CaseRegistry(ROOT / "eval" / "cases")
JUDGES = ["fake-a", "fake-b", "fake-c"]


@pytest.fixture
def engine(settings, repo, blobs) -> ExperimentEngine:
    return ExperimentEngine(settings, repo, blobs, EvalStore(MemoryKV()))


def test_expert_formula_t1():
    m = prf(60, 4, 43)
    assert (round(m.precision, 2), round(m.recall, 2), round(m.f1, 2)) == (0.58, 0.94, 0.72)


# ---- requirements: strict vs. lenient, quote check (FR-21) -----------------------------------------


class AnswerClient:
    provider = "stub"

    def __init__(self, verdicts: list[RequirementVerdict]) -> None:
        self.answer = RequirementsAnswer(verdicts=verdicts)

    def generate_structured(self, **kwargs):
        raw = self.answer.model_dump_json()
        return StructuredResult(self.answer, raw, LLMUsage("stub", "stub-model", 10, 5, 0, 1))


def _score_requirements(settings, blobs, source: str, verdicts: list[RequirementVerdict]) -> ScoreOutput:
    case = CASES.get("R")
    caller = JudgeCaller(
        settings, "anthropic", EvalStore(MemoryKV()), blobs, "t", client=AnswerClient(verdicts)
    )
    out = ScoreOutput()
    target = Target("t", Unit(unit_id="u", case_id="R", condition_id="c"), case, "language", source)
    env = ScoringEnv(settings, blobs, ROOT / "eval")
    return SCORERS["requirements"].score(target, env, JudgeSession(caller, "requirements", out))


SOURCE = """category System {
  asset Machine {
    | compromise
  }
  asset Credentials {
    | use
  }
}
associations {
  Machine [machines] * <-- MachineCredentialAuth --> * [credentials] Credentials
}
"""


def _verdict(req: str, present: bool, quote: str = "", ident: str = "") -> RequirementVerdict:
    return RequirementVerdict(requirement_id=req, present=present, evidence_quote=quote, identifier=ident)


def test_req15_strict_vs_lenient(settings, blobs):
    line = "Machine [machines] * <-- MachineCredentialAuth --> * [credentials] Credentials"
    verdicts = [_verdict("REQ-15", True, line, "MachineCredentialAuth")]
    out = _score_requirements(settings, blobs, SOURCE, verdicts)
    decisions = {(d.type, d.key): d.value for d in out.decisions}
    assert decisions[("requirement_present", "REQ-15")] is True
    assert decisions[("requirement_present_strict", "REQ-15")] is False  # the catalogue name is AuthData
    assert out.values["present_lenient"] == 1 and out.values["present_strict"] == 0
    assert out.values["semantic_errors_lenient"] == 19 and out.values["semantic_errors_strict"] == 20
    assert out.values["missing_answers"] == 19

    named = SOURCE.replace("MachineCredentialAuth", "AuthData")
    out = _score_requirements(settings, blobs, named, [_verdict("REQ-15", True, line.replace(
        "MachineCredentialAuth", "AuthData"), "AuthData")])  # fmt: skip
    assert out.values["present_lenient"] == 1 and out.values["present_strict"] == 1


def test_quote_not_in_language_invalidates_the_answer(settings, blobs):
    verdicts = [_verdict("REQ-2", True, "asset Operator {", "Operator"), _verdict("REQ-3", False)]
    out = _score_requirements(settings, blobs, SOURCE, verdicts)
    decisions = {(d.type, d.key): d.value for d in out.decisions}
    assert decisions[("requirement_present", "REQ-2")] is None
    assert decisions[("requirement_present", "REQ-3")] is False
    assert out.values["invalid_answers"] == 1 and out.values["present_lenient"] == 0


def test_quote_and_strict_helpers():
    assert quote_occurs("asset   Machine {\n | compromise", SOURCE)
    assert not quote_occurs("", SOURCE)
    req = {"strict_name": True, "strict_names": ["AuthData"]}
    assert strict_ok(req, "AuthData", "") and strict_ok(req, "", "A <-- AuthData --> B")
    assert not strict_ok(req, "AuthDataLink", "A <-- AuthDataLink --> B")
    assert strict_ok({"strict_name": False}, "x", "")


# ---- judge matrix and agreement (FR-23, FR-24) -----------------------------------------------------


def test_matrix_value_headline_and_bias():
    m = matrix_value({"gemini": 0.6, "anthropic": 0.8, "openai": 0.7}, "gemini")
    assert m.headline == pytest.approx(0.75) and m.self_judged == 0.6
    assert m.homologous_bias == pytest.approx(-0.15)
    m = matrix_value({"fake-a": 0.5, "fake-b": 0.7}, "fake")
    assert m.headline == pytest.approx(0.6) and m.self_judged is None and m.homologous_bias is None


def test_krippendorff_canonical_example():
    # Krippendorff (2011), 4 coders x 12 units, values 1-5 (missing = None)
    rows = [
        [1, 1, None, 1], [2, 2, 3, 2], [3, 3, 3, 3], [3, 3, 3, 3], [2, 2, 2, 2], [1, 2, 3, 4],
        [4, 4, 4, 4], [1, 1, 2, 1], [2, 2, 2, 2], [None, 5, 5, 5], [None, None, 1, 1], [None, None, 3, None],
    ]  # fmt: skip
    assert krippendorff_alpha(rows, "nominal") == pytest.approx(0.743, abs=1e-3)
    assert krippendorff_alpha(rows, "ordinal", (1, 2, 3, 4, 5)) == pytest.approx(0.815, abs=1e-3)


def test_q2b_rescoring_with_three_judges(engine):
    overrides = {"cases": ["R", "T1"], "artefacts": {"R": ["mal_llm", "base_llm"], "T1": ["mal_llm_er2025"]},
                 "judges": JUDGES}  # fmt: skip
    engine.create("A-CAL", overrides, "q2b")
    doc = engine.run("q2b")
    assert doc.status == "finished" and {u.status for u in doc.units} == {"done"}
    records = current_records(engine, "q2b")
    assert not [r for r in records if r.error]
    expert = [r for r in records if r.scorer == "expert"]
    assert {r.judge for r in expert} == set(JUDGES)
    for r in expert:
        v = r.values
        assert v["matched"] + v["reference_only"] == v["aspects_reference"] or v["matched"] > 0
        p = prf(int(v["matched"]), int(v["reference_only"]), int(v["generated_only"]))
        assert v["f1"] == pytest.approx(p.f1, abs=1e-6)
        assert v["content"] in ("LOW", "MEDIUM", "HIGH")
    req = [r for r in records if r.scorer == "requirements"]
    assert {(r.artefact, r.judge) for r in req} == {
        (a, j) for a in ("mal_llm", "base_llm") for j in (*JUDGES, "majority")
    }
    majority = next(r for r in req if r.judge == "majority" and r.artefact == "mal_llm")
    assert majority.values["requirements"] == 20
    alpha = agreement(records)
    assert set(alpha) >= {"requirement_present", "aspect_matched", "content_level", "style_level"}
    assert alpha["requirement_present"]["decisions"] == 40
    assert alpha["requirement_present"]["judges"] == JUDGES
    # three slightly different offline judges: agreement is high but not trivially perfect everywhere
    values = [a["alpha"] for a in alpha.values() if a["alpha"] is not None]
    assert values and all(-1.0 <= v <= 1.0 for v in values)


def test_dry_run_counts_expert_calls(engine, settings):
    engine.create(
        "A-CAL", {"cases": ["T1"], "artefacts": {"T1": ["mal_llm_er2025"]}, "judges": JUDGES}, "q2b-dry"
    )
    assert settings.eval_expert_alignment == "combined"  # default (D-066)
    assert engine.dry_run("q2b-dry")["per_provider"]["judge:fake-a"]["llm_calls"] == 3 + 2
    engine.settings = settings.model_copy(update={"eval_expert_alignment": "per_pair"})
    per_pair = engine.dry_run("q2b-dry")["per_provider"]["judge:fake-a"]["llm_calls"]
    assert per_pair == 3 + 2 * 60  # 60 matched pairs in ER 2025 for T1


def test_er2025_compiler_rows(engine):
    case = CASES.get("R")
    env = ScoringEnv(engine.settings, engine.blobs, ROOT / "eval")
    unit = Unit(unit_id="u", case_id="R", condition_id="er2025", artefact="base_llm")
    out = SCORERS["compiler"].score(
        Target("t", unit, case, "base_llm", case.reference_text("base_llm")), env, None
    )
    assert out.values["passed"] is False and int(out.values["errors"] or 0) >= 1
    assert out.values["size_from_compiler"] is False and int(out.values["assets"] or 0) > 0
    json.dumps(out.values)  # plain values only


def test_a_failing_judge_is_reported_not_silently_dropped(engine, monkeypatch):
    """D-067: a judge whose calls fail (e.g. a rejected temperature) shows in the log and the judge status."""
    from mal_copilot.evaluation.service import EvaluationService

    real_ask = JudgeCaller.ask

    def ask(self, *args, **kwargs):
        if self.judge == "fake-c":
            raise RuntimeError("Unsupported value: 'temperature' does not support 0 with this model")
        return real_ask(self, *args, **kwargs)

    monkeypatch.setattr(JudgeCaller, "ask", ask)
    overrides = {"cases": ["R"], "artefacts": {"R": ["mal_llm"]}, "judges": JUDGES}
    engine.create("A-CAL", overrides, "q2b-fail")
    engine.run("q2b-fail")
    doc = engine.get("q2b-fail")
    warnings = [e.message for e in doc.log if e.level == "warning"]
    assert any(m.startswith("judge fake-c: 1 of 1 records failed") and "temperature" in m for m in warnings)
    service = EvaluationService.__new__(EvaluationService)
    service.engine = engine
    judges = service.judges("q2b-fail")
    assert judges["judges"] == JUDGES
    assert judges["judge_status"]["fake-c"]["failed"] == 1 and judges["judge_status"]["fake-c"]["valid"] == 0
    assert "temperature" in judges["judge_status"]["fake-c"]["first_error"]
    assert judges["agreement"]["requirement_present"]["judges"] == ["fake-a", "fake-b"]


def test_openai_judge_sends_no_temperature_by_default(engine, settings):
    from mal_copilot.evaluation.judges import judge_temperature

    assert judge_temperature(settings, "openai") is None  # GPT-5 models reject temperature 0 (D-067)
    assert judge_temperature(settings, "anthropic") == settings.eval_judge_temperature
    doc = engine.create("A-SYN", {"judges": ["anthropic", "openai"]}, "q1-temps")
    temps = doc.manifest.temperatures
    assert temps["judge:openai"] == "provider default" and temps["judge:anthropic"] == 0.0
    assert temps["generator"] in ("provider default", settings.temperature)
    assert doc.manifest.retrieval is not None and doc.manifest.retrieval.split(":")[0] in ("on", "off")


def test_retrieval_on_is_refused_when_retrieval_is_not_available(engine, settings):
    """D-067: an "on" condition must not silently run without an index."""
    from mal_copilot.evaluation.experiments import ExperimentError

    engine.settings = settings.model_copy(update={"rag_index_path": None})
    with pytest.raises(ExperimentError) as err:
        engine.create("A-SYN", {"judges": [], "factors": {"retrieval": ["on"]}}, "q4-no-rag")
    assert err.value.code == "RETRIEVAL_UNAVAILABLE"


def test_model_factor_picks_the_cheap_model(settings):
    """D-068: the model factor "cheap" generates with the provider's cheap model."""
    import yaml

    from mal_copilot.evaluation.conditions import expand_conditions
    from mal_copilot.evaluation.models import ExperimentSpec

    data = yaml.safe_load((ROOT / "eval/experiments/A-SEM.yaml").read_text())
    data["factors"] |= {"provider": ["main"], "pipeline": ["copilot"], "model": ["cheap"]}
    conditions = expand_conditions(ExperimentSpec.model_validate(data), settings)
    assert {c.model for c in conditions} == {settings.cheap_model()}


def test_templates_follow_the_protocol():
    """D-079: retrieval off, A-SYN/A-ROLE sequential on three providers, A-SEM = pinned Gemini x
    {copilot, baseline}, B-ADH/B-OVR on the reference stage 1."""
    import yaml

    from mal_copilot.evaluation.models import ExperimentSpec

    def load(name: str) -> ExperimentSpec:
        path = ROOT / "eval" / "experiments" / f"{name}.yaml"
        return ExperimentSpec.model_validate(yaml.safe_load(path.read_text()))

    syn, role, sem, adh, ovr = (load(n) for n in ("A-SYN", "A-ROLE", "A-SEM", "B-ADH", "B-OVR"))
    for spec in (syn, role):
        assert spec.sequential and spec.factors.retrieval == ["off"] and len(spec.factors.provider) == 3
        assert spec.cases == ["R"] and spec.repetitions == 5
    assert syn.factors.pipeline == ["copilot", "baseline"] and role.factors.pipeline == ["baseline_rolefix"]
    assert sem.factors.provider == ["gemini"] and sem.factors.pipeline == ["copilot", "baseline"]
    assert "preview" not in sem.models["gemini"] and sem.repetitions == 3
    assert adh.fixed_stage == ovr.fixed_stage == "reference"
    assert adh.factors.context_mode == ["full", "artifact_only", "no_decisions"]
    assert ovr.perturbation == "override_reference_decision" and ovr.factors.context_mode == ["full"]


def test_evaluation_main_is_pinned_without_any_deployment_setting(settings):
    """D-071: "main" is the pinned GPT-5.5 snapshot for any ordinary-run provider; offline stays fake."""
    from mal_copilot.config import Settings
    from mal_copilot.evaluation.conditions import generator_models, resolve_provider
    from mal_copilot.evaluation.judges import judge_model

    server = Settings(_env_file=None, llm_provider="gemini")  # type: ignore[call-arg]
    assert resolve_provider("main", server) == "openai"
    assert generator_models("openai", server)["main"] == "gpt-5.5-2026-04-23"
    assert generator_models("openai", server)["cheap"] == "gpt-6.1-terra"
    # the cheap model of the evaluation does not follow the cheap model of ordinary runs (D-076)
    moved = server.model_copy(update={"model_cheap": "other-cheap", "llm_provider": "openai"})
    assert generator_models("openai", moved)["cheap"] == "gpt-6.1-terra"
    assert judge_model(server, "openai") == "gpt-5.5-2026-04-23"
    assert resolve_provider("main", settings) == "fake"  # offline tests and demos


def test_retrieval_is_explicit_in_every_template():
    """D-073, D-079: retrieval is off in every template."""
    import yaml

    from mal_copilot.evaluation.models import ExperimentSpec

    for path in sorted((ROOT / "eval" / "experiments").glob("*.yaml")):
        spec = ExperimentSpec.model_validate(yaml.safe_load(path.read_text()))
        if spec.generation not in ("stage1", "lifecycle"):
            continue
        assert spec.factors.retrieval == ["off"], spec.id
