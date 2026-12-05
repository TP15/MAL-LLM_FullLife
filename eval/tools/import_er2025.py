"""Import the ER 2025 evaluation material into ``eval/cases`` (WP7 M1).

Reads a checkout of the legacy repository ``TP15/MAL-LLM`` (folder ``EVAL_MAL``) and writes

* ``eval/cases/R/``     - incident report IR-2025-0427, the 20-requirement catalogue and the reference
  outputs of ER 2025 (MAL-LLM, Base-LLM),
* ``eval/cases/T1..T5`` - MITRE page text, enterpriseLang reference, MAL-LLM output of ER 2025 and the
  stored ExPerT answers (prompts 3a-3d),
* ``eval/cases/er2025_reference.json`` - tables 1 and 2 of ER 2025 as far as they are in the
  repository (requirement scores per method, ExPerT counts, content/style levels).

The human participants of ER 2025 are not part of the evaluation (D-046): only the sheets of the
two LLM methods are read, no participant output or score is imported.

Usage::

    uv run --with openpyxl python eval/tools/import_er2025.py --legacy ../mal-llm
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "cases"

#: (case id, ER 2025 ID, actual ATT&CK ID, name, legacy folder, reference file, generated file)
TECHNIQUES = [
    (
        "T1",
        "T0817",
        "T1189",
        "Drive-by Compromise",
        "DrivebyCompromise",
        "driveByCompromise.mal",
        "generated_model.mal",
    ),
    (
        "T2",
        "T0819",
        "T1190",
        "Exploit Public-Facing Application",
        "exploitPublicFacing Application",
        "exploitPublicFacingApplication.mal",
        "generated_model (1).mal",
    ),
    (
        "T3",
        "T0862",
        "T0862",
        "Supply Chain Compromise",
        "supplyChainCompromise",
        "supplyChainCompromise.mal",
        "generated_model (1).mal",
    ),
    (
        "T4",
        "T0865",
        "T1566.001",
        "Phishing: Spearphishing Attachment",
        "spearphishingAttachement",
        "spearphishingAttachment.mal",
        "generated_model.mal",
    ),
    (
        "T5",
        "T0866",
        "T1133",
        "External Remote Services",
        "explotationOfREmoteServices",
        "exploitationOfRemoteServices.mal",
        "generated_model (1).mal",
    ),
]


#: Requirements whose catalogue name must be used verbatim under the strict count (ER 2025 rule).
STRICT_NAMES = {"REQ-15": ["AuthData"]}

EXPERT_FILES = {
    "3a_reference.json": "Prompt3a_REF_Result.json",
    "3a_generated.json": "Prompt3a_MALM_Result.json",
    "3b.json": "Prompt3b_Result.json",
    "3c.json": "Prompt 3c_Result.json",
    "3d.json": "Prompt3D_Result.json",
}


def load_workbook(path: Path) -> dict[str, list[list[object]]]:
    import openpyxl  # only needed by this import script

    wb = openpyxl.load_workbook(path, data_only=True)
    return {ws.title: [list(r) for r in ws.iter_rows(values_only=True)] for ws in wb.worksheets}


def requirement_rows(rows: list[list[object]]) -> dict[str, int]:
    return {str(r[0]): int(r[5]) for r in rows if isinstance(r[0], str) and r[0].startswith("REQ-")}


def level(path: Path, key: str) -> str | None:
    match = re.search(rf'"{key}"\s*:\s*"(\w+)"', path.read_text(encoding="utf-8"))
    return match.group(1).upper() if match else None


def expert_counts(path: Path) -> tuple[int, int, int]:
    data = json.loads(path.read_text(encoding="utf-8"))
    matched, ref_only, gen_only = (len(v) for v in data.values())  # key names differ per technique
    return matched, ref_only, gen_only


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--legacy", type=Path, required=True, help="checkout of TP15/MAL-LLM")
    args = parser.parse_args()

    legacy: Path = args.legacy
    quant, qual = legacy / "EVAL_MAL" / "QUANTEval", legacy / "EVAL_MAL" / "QUALEval"
    commit = subprocess.run(
        ["git", "-C", str(legacy), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()

    # ---- case R -----------------------------------------------------------------------------------
    sheets = load_workbook(quant / "Evaluation_Quant.xlsx")
    case_r = ROOT / "R"
    (case_r / "references").mkdir(parents=True, exist_ok=True)
    catalogue = []
    for row in sheets["Grading catalog"]:
        if isinstance(row[0], str) and row[0].startswith("REQ-"):
            req = str(row[0])
            catalogue.append(
                {
                    "id": req,
                    "section": row[1],
                    "subsection": row[2],
                    "item": row[3],
                    "description": row[4],
                    "notes": row[5],
                    "strict_name": req in STRICT_NAMES,
                    "strict_names": STRICT_NAMES.get(req, []),
                }
            )
    (case_r / "catalogue.json").write_text(json.dumps(catalogue, indent=2, ensure_ascii=False) + "\n")

    copies = {
        "mal_llm.mal": "MALLM/Evaluate_MAL.mal",
        "base_llm.mal": "LLMResult/result.mal",
        "base_llm_corrected.mal": "LLMResult/result_corrected.mal",
    }
    for target, source in copies.items():
        text = (quant / source).read_text(encoding="utf-8")
        (case_r / "references" / target).write_text(text, encoding="utf-8")

    methods = []
    scored = {"base_llm": sheets["LLM"], "mal_llm": sheets["MALLLM"]}
    order = ["base_llm", "mal_llm"]
    for method in order:
        items = requirement_rows(scored[method])
        present = sum(items.values())
        methods.append(
            {
                "id": method,
                "kind": "llm",
                "label": {"base_llm": "Base-LLM", "mal_llm": "MAL-LLM"}[method],
                "output": f"R/references/{method}.mal",
                "requirements_present": present,
                "semantic_errors": 20 - present,
                "items": items,
                "syntax_errors": None,  # Table 1 of ER 2025; not in the legacy repository
                "time_seconds": None,
            }
        )

    # The MAL-LLM output file of ER 2025 holds the language, the generated JSON model and the prompt
    # that was actually used (the incident report as given to all methods).
    combined = (quant / "MALLM/Evaluate_MAL.mal").read_text(encoding="utf-8")
    cut = combined.index("\n{\n") + 1
    model, end = json.JSONDecoder().raw_decode(combined[cut:])
    (case_r / "references" / "mal_llm.mal").write_text(combined[:cut], encoding="utf-8")
    (case_r / "references" / "mal_llm.json").write_text(
        json.dumps(model, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (case_r / "inputs").mkdir(exist_ok=True)
    report = combined[cut + end :].lstrip("\n")
    (case_r / "inputs" / "incident_report.md").write_text(report, encoding="utf-8")

    notebook = json.loads((legacy / "MAL-LLM" / "MAL_LLM.ipynb").read_text(encoding="utf-8"))
    cell = "".join(notebook["cells"][12]["source"])  # "MAL + RAG": prompt, schema, transpiler, example
    example = cell.split("example_prompt = ( r'''", 1)[1].split("''')", 1)[0]
    (case_r / "inputs" / "incident_report_notebook.md").write_text(example, encoding="utf-8")

    # ---- historical MAL-LLM baseline (D-044): prompt and schema verbatim ---------------------------
    baseline = ROOT.parent / "baselines" / "mal_llm_2025"
    baseline.mkdir(parents=True, exist_ok=True)
    prompt = cell.split('INITIAL_PROMPT_TEMPLATE = """', 1)[1].split('"""', 1)[0]
    (baseline / "system_prompt.txt").write_text(prompt, encoding="utf-8")
    (baseline / "notebook_cell_12.py.txt").write_text(cell, encoding="utf-8")
    (baseline / "SOURCE.json").write_text(
        json.dumps(
            {
                "repository": "TP15/MAL-LLM",
                "commit": commit,
                "file": "MAL-LLM/MAL_LLM.ipynb",
                "cell": 12,
                "model": "gemini-2.5-pro-preview-05-06",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    # ---- cases T1-T5 ------------------------------------------------------------------------------
    techniques = []
    for case_id, er_id, attack_id, name, folder, ref_file, gen_file in TECHNIQUES:
        src, dst = qual / folder, ROOT / case_id
        (dst / "references" / "expert_er2025").mkdir(parents=True, exist_ok=True)
        (dst / "inputs").mkdir(exist_ok=True)
        shutil.copyfile(src / "prompt.txt", dst / "inputs" / "mitre_page.txt")
        shutil.copyfile(src / ref_file, dst / "references" / "enterpriselang.mal")
        generated = (src / gen_file).read_text(encoding="utf-8")
        if "\n{\n" in generated:  # language followed by the generated JSON model (T3)
            cut = generated.index("\n{\n") + 1
            model, _ = json.JSONDecoder().raw_decode(generated[cut:])
            (dst / "references" / "mal_llm_er2025.json").write_text(
                json.dumps(model, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            generated = generated[:cut]
        (dst / "references" / "mal_llm_er2025.mal").write_text(generated, encoding="utf-8")
        for target, source in EXPERT_FILES.items():
            shutil.copyfile(src / "Evaluation" / source, dst / "references" / "expert_er2025" / target)
        matched, ref_only, gen_only = expert_counts(src / "Evaluation" / "Prompt3b_Result.json")
        techniques.append(
            {
                "case_id": case_id,
                "er_id": er_id,
                "attack_id": attack_id,
                "name": name,
                "matched": matched,
                "reference_only": ref_only,
                "generated_only": gen_only,
                "content": level(src / "Evaluation" / "Prompt 3c_Result.json", "content_alignment_score"),
                "style": level(src / "Evaluation" / "Prompt3D_Result.json", "style_alignment_score"),
                "published": None,
            }
        )

    reference = {
        "description": "Reference data of ER 2025 (read-only, FR-5); written by eval/tools/import_er2025.py.",
        "source": {"repository": "TP15/MAL-LLM", "commit": commit, "folder": "EVAL_MAL"},
        "table1": {"methods": methods, "pending": ["syntax_errors", "time_seconds"]},
        "table2": {"techniques": techniques},
    }
    out = ROOT / "er2025_reference.json"
    if out.exists():  # keep values entered by hand (published table values, table-1 numbers)
        old = json.loads(out.read_text(encoding="utf-8"))
        for new, before in zip(reference["table2"]["techniques"], old["table2"]["techniques"], strict=True):
            new["published"] = before.get("published")
        previous = {m["id"]: m for m in old["table1"]["methods"]}
        for new in reference["table1"]["methods"]:
            prev = previous.get(new["id"], {})
            for key in ("syntax_errors", "time_seconds", "published"):
                new[key] = prev.get(key)
        reference["table1"]["pending"] = old["table1"].get("pending", [])
        for table in ("table1", "table2"):
            for key in ("source", "note"):
                if key in old[table]:
                    reference[table][key] = old[table][key]
    out.write_text(json.dumps(reference, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
