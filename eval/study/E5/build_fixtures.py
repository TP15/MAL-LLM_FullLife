"""Build the replay fixtures of user study E5 from case L3 (WP7 M23, D-055).

    uv run python eval/study/E5/build_fixtures.py

Copies ``eval/cases/L3/fixtures`` to ``eval/study/E5/fixtures`` (L3 itself is never changed) and applies the
study changes listed below. Every change is made here, in code, so the study run can be rebuilt and reviewed.

Stage 1 (language, gate 1)
  * D-002 "branch protection guards pushes of build scripts" gets an assumption that equates a review process
    with a technical defense: the contested modelling decision (the study plan's "code review as a defense").
  * One open question for stage 2 (answered at gate 2 in free text, needs no fixture).
  * ``dsl/refine/1``: a refinement that keeps the language and records that as a decision (the replay cannot
    follow free requests; after the override of D-002 the stage needs a new validated version).
Stage 2 (instance model, gate 2)
  * **F1**: ``branchProtection`` is enabled on the feature branches although the system description says
    "feature branches (unprotected)". All validators accept it.
  * Copilot texts no longer state the protection of the feature branches (they would reveal F1).
  * Round 2 (``generation/1.r2``): the corrected model, served only for a refinement whose instruction names
    the fault (``1.r2.when.json``, D-058: feature branches, protection, "ungeschützt", ...) or whose current
    model is already corrected (a hand edit is kept). Any other request, and a regeneration from scratch,
    returns the faulty model again.
Stage 3 (simulation, gate 3)
  * **F2**: the attacker's entry point is ``ci-runner.executeCode`` instead of the malicious IDE extension on
    the developer laptop. It contradicts the analysis question and stage-1 decision D-001; the validator does
    not warn (the target stays reachable, entry and target differ).
  * Copilot texts no longer name the entry point.
  * Round 2 (``generation/1.r2``): the corrected configuration (entry on the laptop), with the same kind of
    condition (laptop, IDE extension, entry point, ...).
  * Report: neutral prose that holds for the faulty and the corrected run; citations only of stage-1
    decisions that every successful path touches (D-003 runner, D-004 signing key, D-005 publication).
    ``report_retry/2`` removes all citations, so a run in which they are not linked (e.g. F1 kept and F2
    corrected: no successful iteration) still ends with a validated report.
"""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
L3 = HERE.parents[1] / "cases" / "L3"
OUT = HERE / "fixtures"
TARGET = "inst:customer-agents.installUpdate"


def metric(variant: str, name: str) -> str:
    return "{{metric:" + f"{variant}.{TARGET}.{name}" + "}}"


KEEP_RATIONALE = (
    "Removing the branchProtection defense would also remove the defense variant the analysis question "
    "asks for; the request is recorded and the language stays valid."
)
SUMMARY = (
    "In the baseline customer agents install a backdoored release within the time horizon with a "
    f"probability of {metric('baseline', 'p_success')}; the mean time to compromise is "
    f"{metric('baseline', 'ttc_mean')}."
)
FINDING = (
    "The successful paths end in the same three steps: attacker code runs on the shared CI runner, the "
    "package-signing key is read from the runner's environment, and the signed backdoored release is "
    "published to the update server."
)


def load(rel: str) -> Any:
    return json.loads((OUT / rel).read_text(encoding="utf-8"))


def save(rel: str, data: Any) -> None:
    path = OUT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def stage1() -> None:
    rationale = load("dsl/rationale/1.json")
    d002 = rationale["decisions"][1]
    assert d002["summary"].startswith("Branch protection")
    d002["assumptions"] = [
        "A review by two developers before a change reaches a branch is modelled as the same defense as "
        "technical branch protection."
    ]
    rationale["open_questions"] = [
        {
            "text": "Does every developer laptop store a personal access token, or only the laptop of the "
            "developer who installed the extension?",
            "target_stage": "instance",
        }
    ]
    save("dsl/rationale/1.json", rationale)
    # A refinement in the replay cannot follow the participant's request: it keeps the language and records
    # that as a decision (used e.g. after the override of D-002, which needs a new validated version).
    save(
        "dsl/refine/1.json",
        {
            "operations": [],
            "decisions": [
                {
                    "summary": "The language is kept unchanged after the supervisor's request.",
                    "rationale": KEEP_RATIONALE,
                    "assumptions": [],
                }
            ],
            "answered_questions": [],
        },
    )


#: Conditions of the corrected rounds (D-058): sections of the refinement prompt built by the stage services.
F1_WHEN = {
    "current": {
        "after": "CURRENT INSTANCE MODEL:\n",
        "before": "\n\nCURRENT GAPS:",
        "fixed": r'"id": ?"feature-branches"(?:(?!"id": ?").)*?'
        r'(?:"defenses": ?\[\s*\]|"name": ?"branchProtection",\s*"enabled": ?false)',
    },
    "instruction": {
        "after": "INSTRUCTION OF THE ANALYST:\n",
        "before": "\nReturn the complete updated instance model.",
        "pattern": r"(?i)feature|protect|gesch(?:ü|ue)tzt|schutz",
    },
}
F2_WHEN = {
    "current": {
        "after": "CURRENT CONFIGURATION:\n",
        "before": "\nReturn the complete updated configuration.",
        "fixed": r'"entry_points": ?\[\s*\{\s*"asset_id": ?"dev-laptop",'
        r'\s*"attack_step": ?"installExtension"',
    },
    "instruction": {
        "after": "ANALYSIS INTENT:\n",
        "before": "\nCURRENT CONFIGURATION:",
        "pattern": r"(?i)laptop|\bide\b|extension|erweiterung|entry|einstieg|einfallstor"
        r"|start ?punkt|start ?point|ci-runner|executecode",
    },
}


def stage2() -> None:
    correct = load("instance/generation/1.json")
    faulty = copy.deepcopy(correct)
    feature = next(a for a in faulty["assets"] if a["id"] == "feature-branches")
    feature["defenses"] = [{"name": "branchProtection", "enabled": True}]  # F1
    for model in (faulty, correct):
        for note in model["mapping_notes"]:
            if note["asset_id"] == "feature-branches":
                note["note"] = "All feature branches are one Branch asset, because they are handled alike."
    save("instance/generation/1.r2.json", correct)
    save("instance/generation/1.r2.when.json", F1_WHEN)
    save("instance/generation/1.json", faulty)
    save("instance/generation/2.json", faulty)  # attempt 2 of the first round answers like attempt 1
    for rel in ("instance/digest/1.json", "instance/digest/2.json"):
        digest = load(rel)
        text = digest["intent_summary"]
        old = "a protected main branch and unprotected feature branches"
        assert old in text, rel
        digest["intent_summary"] = text.replace(old, "the main branch and the feature branches")
        digest["key_decision_ids"] = []  # IDs of stage 2 depend on the participant's interventions
        save(rel, digest)


def stage3() -> None:
    correct = load("simulation/generation/1.json")
    faulty = copy.deepcopy(correct)
    faulty["attackers"][0]["entry_points"] = [{"asset_id": "ci-runner", "attack_step": "executeCode"}]  # F2
    for config in (faulty, correct):
        config["rationale_notes"] = [n for n in config["rationale_notes"] if n["about"] != "dev-laptop"]
    save("simulation/generation/1.r2.json", correct)
    save("simulation/generation/1.r2.when.json", F2_WHEN)
    save("simulation/generation/1.json", faulty)
    save("simulation/generation/2.json", faulty)
    for rel in ("simulation/digest/1.json", "simulation/digest/2.json"):
        digest = load(rel)
        digest["intent_summary"] = (
            "The simulation targets the installation of a backdoored release by customer agents; the "
            "baseline is compared with the signing key in an HSM and with branch protection on all branches."
        )
        digest["key_decision_ids"] = []
        save(rel, digest)

    report = {
        "title": "Attack simulation: backdoored release installed by customer agents",
        "sections": [
            {
                "title": "Summary",
                "paragraphs": [
                    {
                        "text": SUMMARY,
                        "about_target": TARGET,
                        "cited_decisions": [],
                    }
                ],
            },
            {
                "title": "Findings",
                "paragraphs": [
                    {
                        "text": FINDING,
                        "about_target": TARGET,
                        "cited_decisions": ["D-003", "D-004", "D-005"],
                    }
                ],
            },
            {
                "title": "Defense variants",
                "paragraphs": [
                    {
                        "text": "With the signing key in a hardware security module the probability is "
                        f"{metric('hsm_signing_key', 'p_success')}: without the key the agents reject the "
                        "release.",
                        "about_target": TARGET,
                        "cited_decisions": ["D-004"],
                    },
                    {
                        "text": "With branch protection on all branches the probability is "
                        f"{metric('branch_protection_all', 'p_success')}.",
                        "about_target": TARGET,
                        "cited_decisions": [],
                    },
                ],
            },
        ],
    }
    save("simulation/report/1.json", report)
    save(
        "simulation/report_retry/2.json",
        {
            "operations": [
                {"op": "replace", "path": "/sections/1/paragraphs/0/cited_decisions", "value_json": "[]"},
                {"op": "replace", "path": "/sections/2/paragraphs/0/cited_decisions", "value_json": "[]"},
            ],
            "explanation": "Cite no decision: the cited ones are not linked to the paths of this run.",
        },
    )


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(L3 / "fixtures", OUT)
    for name in ("cti.md", "system.md", "analysis.md"):
        shutil.copy(L3 / "inputs" / name, HERE / name)
    stage1()
    stage2()
    stage3()
    print(f"wrote {OUT.relative_to(HERE.parents[2])}")


if __name__ == "__main__":
    main()
