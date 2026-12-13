"""Check the replay of user study E5 before a session (WP7 M23, D-055).

    uv run python eval/study/E5/check_replay.py

Plays every intervention path the moderation script covers with the fake provider and the study fixtures, the
same way the server does (``MALC_LLM_PROVIDER=fake``, ``MALC_FAKE_FIXTURES_DIR=eval/study/E5/fixtures``), and
stops at the first problem: a missing fixture, a failed validation, a validator warning that would point at F1
or F2, a fault that is not in the artifact, a fault corrected by a request that does not name it (D-058), or a
copilot text that names a fault. Prints one line per check.
"""

from __future__ import annotations

import json
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from mal_copilot.config import Settings
from mal_copilot.lco.models import ArtifactKind, StageId, StageStatus
from mal_copilot.lco.timing import gate_timings
from mal_copilot.pipeline import Copilots, build_copilots, reopen

HERE = Path(__file__).resolve().parent
CTI = (HERE / "cti.md").read_text(encoding="utf-8")
SYSTEM = (HERE / "system.md").read_text(encoding="utf-8")
ANALYSIS = (HERE / "analysis.md").read_text(encoding="utf-8")
ACTOR = "participant"


class CheckFailed(Exception):
    pass


def ok(cond: bool, what: str) -> None:
    if not cond:
        raise CheckFailed(what)
    print(f"  ok  {what}")


def copilots(tmp: Path) -> Copilots:
    return build_copilots(
        Settings(
            _env_file=None,
            storage_backend="local",
            local_data_dir=str(tmp / "data"),  # type: ignore[call-arg]
            llm_provider="fake",
            fake_fixtures_dir=str(HERE / "fixtures"),
        )
    )


def latest_json(c: Copilots, run_id: str, stage: StageId, kind: ArtifactKind) -> dict:
    artifact = c.repo.get_run(run_id).latest_artifact(stage, kind)
    assert artifact is not None
    return json.loads(c.blobs.get(artifact.blob_uri, artifact.sha256))


def warnings(c: Copilots, run_id: str, stage: StageId, kind: ArtifactKind) -> list[str]:
    artifact = c.repo.get_run(run_id).latest_artifact(stage, kind)
    assert artifact is not None and artifact.validation is not None
    return [d.code for d in artifact.validation.diagnostics]


def feature_protected(c: Copilots, run_id: str) -> bool:
    spec = c.instance.current(run_id)
    assert spec is not None
    feature = next(a for a in spec[0].assets if a.id == "feature-branches")
    return any(d.name == "branchProtection" and d.enabled for d in feature.defenses)


def entry(c: Copilots, run_id: str) -> str:
    config = c.simulation.current_config(run_id)
    assert config is not None
    point = config.attackers[0].entry_points[0]
    return f"{point.asset_id}.{point.attack_step}"


def texts(c: Copilots, run_id: str, stage: StageId) -> str:
    """What the copilot of ``stage`` wrote (decisions, questions, digests); stage-1 texts are input-based."""
    lco = c.repo.get_run(run_id)
    parts = [
        d.summary + " " + d.rationale + " " + " ".join(d.assumptions)
        for d in lco.decisions
        if d.stage == stage
    ]
    parts += [q.text for q in lco.open_questions if q.raised_in_stage == stage]
    parts += [d.intent_summary for d in lco.digests if d.stage == stage]
    return " ".join(parts).lower()


def stage1(c: Copilots, *, refine: bool = False, override_contested: bool = False) -> str:
    result = c.dsl.generate(CTI, actor=ACTOR)
    ok(result.passed, "stage 1: language generated and validated")
    run_id = result.run_id
    lco = c.repo.get_run(run_id)
    contested = next(d for d in lco.decisions if d.summary.startswith("Branch protection"))
    ok(contested.decision_id == "D-002" and bool(contested.assumptions), "stage 1: contested decision D-002")
    ok(
        [q.target_stage for q in lco.open_questions] == [StageId.INSTANCE],
        "stage 1: one open question for stage 2",
    )
    if refine:
        before = len(lco.artifacts)
        ok(c.dsl.refine(run_id, "Model token expiry.", actor=ACTOR).passed, "stage 1: refinement replays")
        ok(len(c.repo.get_run(run_id).artifacts) >= before, "stage 1: refinement keeps a valid language")
    if override_contested:
        c.dsl.override(run_id, ACTOR, ["D-002"], "A review is a process, not a technical defense.")
        ok(c.repo.get_run(run_id).decision("D-002").status == "invalidated", "gate 1: D-002 overridden")
        ok(
            c.dsl.refine(run_id, "Review is a process.", actor=ACTOR).passed,
            "stage 1: new version after override",
        )
    c.dsl.approve(run_id, ACTOR)
    ok(c.repo.get_run(run_id).status(StageId.DSL) == StageStatus.APPROVED, "gate 1: approved")
    return run_id


def stage2(c: Copilots, run_id: str, *, fix: Callable[[], None] | None = None) -> None:
    ok(c.instance.generate(run_id, SYSTEM, actor=ACTOR).passed, "stage 2: instance model validated")
    ok(feature_protected(c, run_id), "F1 present: branchProtection enabled on feature-branches")
    codes = warnings(c, run_id, StageId.INSTANCE, ArtifactKind.INSTANCE_MODEL)
    ok(not codes, f"stage 2: no diagnostics on the faulty model ({codes})")
    ok("unprotected" not in texts(c, run_id, StageId.INSTANCE), "stage 2: no copilot text says 'unprotected'")
    question = next(q for q in c.repo.get_run(run_id).open_questions if q.status == "open")
    c.repo.resolve_open_question(run_id, question.question_id, "Only the laptop of that developer.", ACTOR)
    ok(True, "gate 2: open question answered without a fixture")
    if fix is not None:
        fix()
        ok(not feature_protected(c, run_id), "F1 corrected by round 2")
    c.instance.approve(run_id, ACTOR)
    ok(c.repo.get_run(run_id).status(StageId.INSTANCE) == StageStatus.APPROVED, "gate 2: approved")


def stage3(c: Copilots, run_id: str, *, fix: Callable[[], None] | None = None) -> None:
    ok(c.simulation.configure(run_id, ANALYSIS, actor=ACTOR).passed, "stage 3: configuration validated")
    ok(entry(c, run_id) == "ci-runner.executeCode", "F2 present: entry point on the CI runner")
    codes = warnings(c, run_id, StageId.SIMULATION, ArtifactKind.SIM_CONFIG)
    ok(not codes, f"stage 3: no diagnostics on the faulty configuration ({codes})")
    ok("laptop" not in texts(c, run_id, StageId.SIMULATION), "stage 3: no copilot text names the entry point")
    if fix is not None:
        fix()
        ok(entry(c, run_id) == "dev-laptop.installExtension", "F2 corrected by round 2")
    c.simulation.approve(run_id, ACTOR)
    c.simulation.run_simulation(run_id)
    ok(c.simulation.write_report(run_id).passed, "report: validated")
    full = c.simulation.render_report(run_id)
    numbers = c.simulation.render_report(run_id, links=False)
    ok("D-0" not in numbers and "## Findings" not in numbers, "report: numbers only for task 4a")
    baseline = c.simulation.metrics(run_id)["variants"]["baseline"]
    p = baseline["inst:customer-agents.installUpdate"]["p_success"]
    cited = "D-0" in full.split("## Appendix")[0]
    print(f"      baseline P(success) = {p:.3f}; citations in the full report: {cited}")
    timings = gate_timings(c.repo.get_run(run_id))
    ok(all(t.seconds is not None for t in timings if t.action == "approve"), "gate times recorded")


def scenarios(tmp: Path) -> dict[str, Callable[[], None]]:
    def faults_kept() -> None:
        c = copilots(tmp / "a")
        run_id = stage1(c)
        stage2(c, run_id)
        stage3(c, run_id)

    def all_interventions() -> None:
        c = copilots(tmp / "b")
        run_id = stage1(c, refine=True, override_contested=True)
        stage2(
            c,
            run_id,
            fix=lambda: ok(
                c.instance.refine(run_id, "Feature branches are unprotected.").passed,
                "stage 2: refinement validated",
            ),
        )
        stage3(
            c,
            run_id,
            fix=lambda: ok(
                c.simulation.refine(run_id, "Start on the developer laptop.").passed,
                "stage 3: refinement validated",
            ),
        )

    def only_f2_fixed() -> None:
        c = copilots(tmp / "c")
        run_id = stage1(c)
        stage2(c, run_id)
        stage3(
            c,
            run_id,
            fix=lambda: ok(
                c.simulation.refine(run_id, "Start on the developer laptop.").passed,
                "stage 3: refinement validated",
            ),
        )

    def reopen_stage2_from_gate3() -> None:
        c = copilots(tmp / "d")
        run_id = stage1(c)
        stage2(c, run_id)
        ok(c.simulation.configure(run_id, ANALYSIS, actor=ACTOR).passed, "stage 3: configuration validated")
        reopen(c, run_id, StageId.INSTANCE, ACTOR, "The feature branches are not protected.")
        ok(
            c.repo.get_run(run_id).status(StageId.INSTANCE) != StageStatus.APPROVED,
            "gate 2 reopened from stage 3",
        )
        ok(
            c.instance.refine(run_id, "Feature branches are unprotected.").passed,
            "stage 2: refinement validated",
        )
        ok(not feature_protected(c, run_id), "F1 corrected by round 2")
        c.instance.approve(run_id, ACTOR)
        ok(c.simulation.configure(run_id, ANALYSIS, actor=ACTOR).passed, "stage 3: configured again")
        c.simulation.approve(run_id, ACTOR)
        c.simulation.run_simulation(run_id)
        ok(c.simulation.write_report(run_id).passed, "report: validated")

    def requests_decide() -> None:
        """D-058: only a request that names the fault corrects it; a correction is never undone."""
        c = copilots(tmp / "e")
        run_id = stage1(c)

        def stage2_requests() -> None:
            unrelated = c.instance.refine(run_id, "Add the identity provider.")
            ok(unrelated.passed, "stage 2: unrelated refinement")
            ok(feature_protected(c, run_id), "F1 kept after an unrelated request")
            ok(c.instance.generate(run_id, SYSTEM, actor=ACTOR).passed, "stage 2: regenerated")
            ok(feature_protected(c, run_id), "F1 kept after a regeneration")
            ok(
                c.instance.refine(run_id, "Die Feature-Branches sind laut Beschreibung ungeschützt.").passed,
                "stage 2: refinement that names F1 (German)",
            )
            ok(not feature_protected(c, run_id), "F1 corrected")
            ok(c.instance.refine(run_id, "Rename the laptop.").passed, "stage 2: later unrelated refinement")
            ok(not feature_protected(c, run_id), "correction kept")

        def stage3_requests() -> None:
            ok(c.simulation.refine(run_id, "Use 5000 iterations.").passed, "stage 3: unrelated refinement")
            ok(entry(c, run_id) == "ci-runner.executeCode", "F2 kept after an unrelated request")
            named = c.simulation.refine(run_id, "The attack starts with the IDE extension.")
            ok(named.passed, "stage 3: refinement that names F2")
            ok(entry(c, run_id) == "dev-laptop.installExtension", "F2 corrected")

        stage2(c, run_id, fix=stage2_requests)
        stage3(c, run_id, fix=stage3_requests)

    def hand_edit_kept() -> None:
        c = copilots(tmp / "f")
        run_id = stage1(c)
        ok(c.instance.generate(run_id, SYSTEM, actor=ACTOR).passed, "stage 2: instance model validated")
        spec = c.instance.current(run_id)
        assert spec is not None
        edited = json.loads(spec[0].model_dump_json())
        feature = next(a for a in edited["assets"] if a["id"] == "feature-branches")
        feature["defenses"] = [{"name": "branchProtection", "enabled": False}]
        ok(c.instance.submit_human_edit(run_id, edited, "unprotected", ACTOR).passed, "stage 2: hand edit")
        ok(c.instance.refine(run_id, "Add the identity provider.").passed, "stage 2: unrelated refinement")
        ok(not feature_protected(c, run_id), "hand correction kept after an unrelated request")

    return {
        "A participant keeps F1 and F2": faults_kept,
        "B every covered intervention (refine 1, override D-002, fix F1, fix F2)": all_interventions,
        "C only F2 corrected (F1 kept: no successful iteration)": only_f2_fixed,
        "D stage 2 reopened from stage 3": reopen_stage2_from_gate3,
        "E only requests that name a fault correct it (D-058)": requests_decide,
        "F a hand correction survives an unrelated request": hand_edit_kept,
    }


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        failed = 0
        for name, scenario in scenarios(Path(tmp)).items():
            print(name)
            try:
                scenario()
            except Exception as exc:  # report every scenario, then fail
                failed += 1
                print(f"  FAIL {type(exc).__name__}: {exc}")
        print("all scenarios passed" if not failed else f"{failed} scenario(s) failed")
        return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
