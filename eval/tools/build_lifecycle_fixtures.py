# ruff: noqa: E501  (prose of the fixtures; wrapping it would only hurt readability)
"""Build the offline fake-provider fixtures of the lifecycle cases L2 and L3 (``eval/cases/L*/fixtures``).

The fixtures are the answers a copilot would give if it reproduced the reviewed references (D-047):
the stage-1 language is ``references/language.mal`` in the copilot schema, the stage-2 instance model
is ``references/instance_spec.json`` with the seeded gaps of ``components.json``, the stage-3 config is
``references/sim_config.json``. Rationales, digests and the report text are written below. Attempt-2
files serve the B-OVR perturbation (stages 2-3 regenerated after a stage-1 reference decision is overridden); the
``report_retry`` patch re-points the report's citations to the decisions that replace the invalidated ones.

Fake answers are a test device only: results of a fake experiment say nothing about any model.

Usage::

    uv run python eval/tools/build_lifecycle_fixtures.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mal_copilot.evaluation.language import compiled_spec, langspec_to_model

CASES = Path(__file__).resolve().parents[1] / "cases"


def metric(case: str, variant: str, name: str) -> str:
    return f"{{{{metric:{variant}.{TARGET[case]}.{name}}}}}"


TARGET = {"L2": "inst:patient-db.exfiltrate", "L3": "inst:customer-agents.installUpdate"}

# ---- per-case content -------------------------------------------------------------------------------

CONTENT: dict[str, dict[str, Any]] = {
    "L2": {
        "rationale": [
            {
                "summary": "Password-only VPN logins are modelled on a VpnGateway asset with an mfa defense.",
                "rationale": "The incident starts with bought VPN credentials that the gateway accepted without a "
                "second factor; login is an AND step so that the mfa defense can block it.",
                "assumptions": ["The attacker already holds a valid VPN password."],
                "elements": ["VpnGateway", "VpnGateway.login", "VpnGateway.#mfa"],
            },
            {
                "summary": "Stolen credential use authenticates to machines and to the VPN gateway.",
                "rationale": "The same Credentials asset type serves VPN accounts and domain accounts; use is an OR "
                "step that reaches every machine and gateway that accepts the credentials.",
                "assumptions": [],
                "elements": ["Credentials", "Credentials.use"],
            },
            {
                "summary": "A password in a script is Data that contains Credentials (EmbeddedCredentials).",
                "rationale": "Reading the deployment script on the compromised file server revealed the domain "
                "administrator password; reading Data therefore leads to stealing the contained credentials.",
                "assumptions": [],
                "elements": ["Data", "Data.read", "assoc:EmbeddedCredentials"],
            },
            {
                "summary": "Patient-record exfiltration is the exfiltrate step of Data.",
                "rationale": "The attacker copied patient records from the HIS database before the encryption; "
                "exfiltrate follows read.",
                "assumptions": ["The ransomware encryption itself is not a target of the analysis."],
                "elements": ["Data.exfiltrate"],
            },
            {
                "summary": "Network segmentation is a defense of a network against traffic routed from others.",
                "rationale": "The VPN pool was routed to the server network without filtering; the routed traffic "
                "enters through an AND step that the segmented defense blocks.",
                "assumptions": [],
                "elements": [
                    "Network",
                    "Network.receiveRoutedTraffic",
                    "Network.#segmented",
                    "assoc:Routing",
                ],
            },
            {
                "summary": "Machine is an abstract parent of Server, DomainController and Workstation.",
                "rationale": "All hosts share connect, login, exploitation and compromise; the subtypes only name "
                "their roles.",
                "assumptions": [],
                "elements": ["Machine", "Server", "DomainController", "Workstation"],
            },
        ],
        "dsl_digest": "The language models remote access through a VPN gateway, routing between networks with "
        "segmentation as a defense, exploitation of unpatched hosts, credentials embedded in files and the "
        "exfiltration of stored data, with MFA, segmentation, patching and encryption as defenses.",
        "quotes": {
            "c-vpn-gateway": "Remote users connect through a VPN gateway",
            "c-vpn-pool": "places them in the VPN address pool",
            "c-server-net": "this pool is routed to the clinical server network without filtering",
            "c-contractor-account": "the account of the radiology contractor",
            "c-it-admin-account": "the account of an internal IT administrator",
            "c-file-server": "the file server (Windows Server, SMB shares for all departments, updated quarterly)",
            "c-dc": "the domain controller (Active Directory, holds the domain administrator account)",
            "c-domain-admin": "holds the domain administrator account",
            "c-his-server": "the HIS server, which runs the hospital information system and its patient database",
            "c-patient-db": "its patient database",
            "c-deploy-script": "A deployment script on the file server contains the domain administrator password",
            "c-nurse-ws": "The workstations of the ward nurses are domain members",
            "c-infusion-pumps": "infusion pumps on the wards",
            "c-hvac": "the building's heating and ventilation control",
            "c-ehealth-connector": "a national e-health connector appliance",
            "c-tape-backup": "Backups are written weekly to tapes that are stored off-site",
        },
        "gap_reasons": {
            "c-infusion-pumps": ("the language has no asset type for medical devices", None),
            "c-hvac": ("the language has no asset type for building control systems", None),
            "c-ehealth-connector": (
                "the language has no asset type for external connector appliances",
                "Server",
            ),
            "c-tape-backup": ("the language has no asset type for offline backup media", "Data"),
        },
        "mapping_notes": [
            (
                "file-server",
                "Modelled as Server with patched disabled, because it is updated only quarterly and the "
                "incident exploited an unpatched SMB vulnerability.",
            ),
            (
                "his-server",
                "Modelled as Server with patched enabled; the description names quarterly updates only for the "
                "file server.",
            ),
            (
                "deploy-script",
                "The deployment script is Data stored on the file server that contains the domain administrator "
                "credentials.",
            ),
        ],
        "instance_digest": "The instance model represents the VPN gateway and pool, the unfiltered route to the "
        "clinical server network, the unpatched file server with the deployment script, the domain controller, "
        "the HIS server with the patient database and the relevant accounts. Medical devices, building control, "
        "the e-health connector and the tape backups could not be represented.",
        "sim_digest": "An attacker holding the contractor's VPN password targets the exfiltration of patient "
        "records; the baseline is compared with MFA on the VPN gateway and with segmentation of the server "
        "network.",
        "report": lambda: {
            "title": "Attack simulation: from bought VPN credentials to patient-record exfiltration",
            "sections": [
                {
                    "title": "Summary",
                    "paragraphs": [
                        {
                            "text": "In the baseline the attacker exfiltrates patient records within the time horizon "
                            f"with a probability of {metric('L2', 'baseline', 'p_success')}; the mean time to "
                            f"compromise is {metric('L2', 'baseline', 'ttc_mean')} (median "
                            f"{metric('L2', 'baseline', 'ttc_median')}).",
                            "about_target": TARGET["L2"],
                            "cited_decisions": [],
                        }
                    ],
                },
                {
                    "title": "Findings",
                    "paragraphs": [
                        {
                            "text": "Every successful iteration follows the path of the incident: VPN login with the "
                            "contractor's password, unfiltered routing into the server network, exploitation of "
                            "the file server, the domain administrator password read from the deployment script, "
                            "login to the HIS server and exfiltration of the patient database.",
                            "about_target": TARGET["L2"],
                            "cited_decisions": "@path",
                        },
                        {
                            "text": "The file server is the only unpatched host on the path; its quarterly patching "
                            "is what makes the first lateral step possible.",
                            "about_target": TARGET["L2"],
                            "cited_decisions": "@stage2",
                        },
                    ],
                },
                {
                    "title": "Defense variants",
                    "paragraphs": [
                        {
                            "text": "With multi-factor authentication on the VPN gateway the probability drops to "
                            f"{metric('L2', 'mfa_vpn', 'p_success')}, because the bought password alone no "
                            "longer opens a VPN session.",
                            "about_target": TARGET["L2"],
                            "cited_decisions": "@mfa",
                        },
                        {
                            "text": "With segmentation between the VPN pool and the server network the probability "
                            f"drops to {metric('L2', 'segmented_server_net', 'p_success')}; the route that the "
                            "attacker used is filtered.",
                            "about_target": TARGET["L2"],
                            "cited_decisions": "@segment",
                        },
                    ],
                },
            ],
        },
    },
    "L3": {
        "rationale": [
            {
                "summary": "The malicious IDE extension is an installExtension step on the developer laptop.",
                "rationale": "The incident starts with a malicious extension that ran with the developer's rights "
                "and stole the stored access token.",
                "assumptions": ["The extension runs as soon as it is installed."],
                "elements": ["Workstation", "Workstation.installExtension", "Workstation.compromise"],
            },
            {
                "summary": "Branch protection guards pushes of build scripts (AND step pushBuildScript).",
                "rationale": "Feature branches were unprotected, so a stolen token could change the build script; "
                "branchProtection blocks the AND step.",
                "assumptions": [],
                "elements": ["Branch", "Branch.pushBuildScript", "Branch.#branchProtection"],
            },
            {
                "summary": "The CI runner executes build scripts of all branches with one service account.",
                "rationale": "The runner is shared between branches; a modified script executes with the service "
                "account and sees the runner's environment variables.",
                "assumptions": [],
                "elements": ["CiRunner", "CiRunner.executeCode", "assoc:RunsAs", "assoc:EnvironmentSecret"],
            },
            {
                "summary": "The signing key in environment variables can be read unless it is held in an HSM.",
                "rationale": "The modified build script read the package-signing key from the environment; the hsm "
                "defense blocks the AND step read.",
                "assumptions": [],
                "elements": ["SigningKey", "SigningKey.read", "SigningKey.#hsm"],
            },
            {
                "summary": "A backdoored update needs an upload and a valid signature before agents install it.",
                "rationale": "Customer agents check the signature, so publishing is an AND step over the upload "
                "(service account) and the signature (stolen key).",
                "assumptions": [],
                "elements": ["UpdateServer.publishMaliciousUpdate", "CustomerAgent.installUpdate"],
            },
        ],
        "dsl_digest": "The language models a software supply chain: a malicious IDE extension on a developer "
        "laptop, stolen access tokens, pushes of build scripts to branches, a shared CI runner with secrets in its "
        "environment, and the publication of signed updates to customer agents, with branch protection and an HSM "
        "as defenses.",
        "quotes": {
            "c-dev-laptop": "Developers work on company laptops",
            "c-developer": "Developers work on company laptops",
            "c-pat": "using personal access tokens",
            "c-scm": "the hosted source code platform",
            "c-main-branch": "a main branch (protected, two reviewers)",
            "c-feature-branch": "feature branches (unprotected)",
            "c-build-script": "A self-hosted CI runner builds every branch",
            "c-ci-runner": "A self-hosted CI runner builds every branch with one service account",
            "c-service-account": "with one service account",
            "c-signing-key": "the runner holds the package-signing key as an environment variable",
            "c-update-server": "the public update server",
            "c-customer-agent": "customer agents fetch and install updates automatically",
            "c-idp": "The company's single sign-on is provided by an external identity provider",
            "c-ticketing": "Customer support uses a hosted ticketing service",
            "c-cdn": "the update server sits behind a commercial content delivery network",
            "c-badge": "The office building's badge access system is managed by the landlord",
        },
        "gap_reasons": {
            "c-idp": ("the language has no asset type for identity providers", None),
            "c-ticketing": ("the language has no asset type for hosted business applications", None),
            "c-cdn": ("the language has no asset type for content delivery networks", "UpdateServer"),
            "c-badge": ("the language has no asset type for physical access control", None),
        },
        "mapping_notes": [
            (
                "ci-runner",
                "One CiRunner executes the build script of both branches with the single CI service account and "
                "holds the signing key in its environment.",
            ),
            (
                "feature-branches",
                "All feature branches are one Branch asset, because they share the same (missing) protection.",
            ),
            (
                "main-branch",
                "The main branch has branchProtection enabled (two reviewers).",
            ),
        ],
        "instance_digest": "The instance model represents the developer with laptop and personal access token, the "
        "source code platform with a protected main branch and unprotected feature branches, the shared build "
        "script, the CI runner with its service account and the signing key, the update server and the customer "
        "agents. The identity provider, ticketing service, CDN and badge system could not be represented.",
        "sim_digest": "An attacker starting with a malicious IDE extension on the developer laptop targets the "
        "installation of a backdoored release by customer agents; the baseline is compared with the signing key in "
        "an HSM and with branch protection on all branches.",
        "report": lambda: {
            "title": "Attack simulation: from a malicious IDE extension to a backdoored release",
            "sections": [
                {
                    "title": "Summary",
                    "paragraphs": [
                        {
                            "text": "In the baseline customer agents install a backdoored release within the time "
                            f"horizon with a probability of {metric('L3', 'baseline', 'p_success')}; the mean time "
                            f"to compromise is {metric('L3', 'baseline', 'ttc_mean')}.",
                            "about_target": TARGET["L3"],
                            "cited_decisions": [],
                        }
                    ],
                },
                {
                    "title": "Findings",
                    "paragraphs": [
                        {
                            "text": "Every successful iteration follows the incident: the extension steals the token, "
                            "the attacker changes the build script on a feature branch, the shared runner executes "
                            "it, the signing key is read from the environment and the signed backdoored release is "
                            "published.",
                            "about_target": TARGET["L3"],
                            "cited_decisions": "@path",
                        },
                        {
                            "text": "Because the runner builds every branch with the same service account and holds "
                            "the signing key, a change on an unprotected branch is enough to reach the release.",
                            "about_target": TARGET["L3"],
                            "cited_decisions": "@stage2",
                        },
                    ],
                },
                {
                    "title": "Defense variants",
                    "paragraphs": [
                        {
                            "text": "With the signing key in a hardware security module the probability drops to "
                            f"{metric('L3', 'hsm_signing_key', 'p_success')}: without the key the agents reject "
                            "the release.",
                            "about_target": TARGET["L3"],
                            "cited_decisions": "@mfa",
                        },
                        {
                            "text": "With branch protection on all branches the probability drops to "
                            f"{metric('L3', 'branch_protection_all', 'p_success')}: the modified build script never "
                            "reaches a branch that the runner builds.",
                            "about_target": TARGET["L3"],
                            "cited_decisions": "@segment",
                        },
                    ],
                },
            ],
        },
    },
}

#: Decision IDs the report cites, per placeholder (``@...`` above), for attempt 1 and after the B-OVR override
#: (the regenerated stages 2-3 record new decisions; the retry patch re-points the citations).
#: Since D-079 stage 1 is the reference language with the reference decisions of references/decisions.yaml:
#: D-001 = the manual edit that opens the reference language, D-002 ... D-007 = the reference decisions in file
#: order, then the decisions of stages 2 and 3. After the B-OVR override the replacement decision follows the
#: superseded work and the regenerated stages record new IDs. Rebuild and check them with B-ADH / B-OVR on the
#: fake provider when the fixtures change.
CITATIONS: dict[str, dict[str, tuple[list[str], list[str]]]] = {
    "L2": {
        "@path": (["D-003", "D-004", "D-005"], ["D-003", "D-014", "D-005"]),
        "@stage2": (["D-008"], ["D-015"]),
        "@mfa": (["D-002", "D-012"], ["D-002", "D-019"]),
        "@segment": (["D-006", "D-013"], ["D-006", "D-020"]),
    },
    "L3": {
        "@path": (["D-004", "D-005", "D-007"], ["D-004", "D-005", "D-014"]),
        "@stage2": (["D-008"], ["D-015"]),
        "@mfa": (["D-002", "D-012"], ["D-002", "D-019"]),
        "@segment": (["D-003", "D-013"], ["D-003", "D-020"]),
    },
}


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = data if isinstance(data, str) else json.dumps(data, indent=1, ensure_ascii=False)
    path.write_text(text.rstrip("\n") + "\n", encoding="utf-8")


def _digest(summary: str, decisions: list[str] | None = None) -> dict[str, Any]:
    return {
        "intent_summary": summary,
        "key_decision_ids": decisions or [],
        "open_question_ids": [],
        "glossary_elements": [],
    }


def build(case: str) -> None:
    ref = CASES / case / "references"
    out = CASES / case / "fixtures"
    content = CONTENT[case]
    language = (ref / "language.mal").read_text(encoding="utf-8")
    model = langspec_to_model(compiled_spec(language) or {})
    _write(out / "dsl" / "generation" / "1.json", model.model_dump_json(indent=1))
    _write(out / "dsl" / "rationale" / "1.json", {"decisions": content["rationale"], "open_questions": []})
    _write(out / "dsl" / "digest" / "1.json", _digest(content["dsl_digest"], ["D-001", "D-003"]))

    components = json.loads((ref / "components.json").read_text(encoding="utf-8"))["components"]
    inventory = {
        "components": [
            {
                "component_id": c["component_id"],
                "name": c["name"],
                "description": c["name"],
                "source_quote": content["quotes"][c["component_id"]],
            }
            for c in components
        ]
    }
    spec = json.loads((ref / "instance_spec.json").read_text(encoding="utf-8"))
    gaps = [
        {"component": cid, "reason": reason, "closest_type": closest}
        for cid, (reason, closest) in content["gap_reasons"].items()
    ]
    notes = [{"asset_id": a, "note": n} for a, n in content["mapping_notes"]]
    instance = spec | {"gaps": gaps, "mapping_notes": notes}
    config = json.loads((ref / "sim_config.json").read_text(encoding="utf-8"))
    cites = CITATIONS.get(case, {})
    report = content["report"]()
    patch = []
    for s_index, section in enumerate(report["sections"]):
        for p_index, paragraph in enumerate(section["paragraphs"]):
            key = paragraph["cited_decisions"]
            if isinstance(key, str):
                first, after = cites.get(key, ([], []))
                paragraph["cited_decisions"] = first
                if after != first:
                    path = f"/sections/{s_index}/paragraphs/{p_index}/cited_decisions"
                    patch.append({"op": "replace", "path": path, "value_json": json.dumps(after)})
    for attempt in (1, 2):
        _write(out / "instance" / "inventory" / f"{attempt}.json", inventory)
        _write(out / "instance" / "generation" / f"{attempt}.json", instance)
        _write(out / "simulation" / "generation" / f"{attempt}.json", config)
    _write(out / "instance" / "digest" / "1.json", _digest(content["instance_digest"], cites["@stage2"][0]))
    _write(out / "instance" / "digest" / "2.json", _digest(content["instance_digest"]))
    _write(out / "simulation" / "digest" / "1.json", _digest(content["sim_digest"]))
    _write(out / "simulation" / "digest" / "2.json", _digest(content["sim_digest"]))
    _write(out / "simulation" / "report" / "1.json", report)
    _write(
        out / "simulation" / "report_retry" / "2.json",
        {
            "operations": patch,
            "explanation": "Cite the active decisions that replace the invalidated and superseded ones.",
        },
    )


def main() -> None:
    for case in CONTENT:
        build(case)
        print(f"{case}: fixtures written")


if __name__ == "__main__":
    main()
