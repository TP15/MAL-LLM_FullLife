"""WP7 M7/M32: aggregation, tables A, B, C, P, D and the export against golden files (fake LLMs)."""

from __future__ import annotations

import io
import json
import os
import re
import zipfile
from pathlib import Path

import pytest

from mal_copilot.evaluation.aggregate import UnitValue, cell, paired_differences
from mal_copilot.evaluation.experiments import ExperimentEngine
from mal_copilot.evaluation.export import export_experiment
from mal_copilot.evaluation.scoring import current_records
from mal_copilot.evaluation.store import EvalStore, MemoryKV
from mal_copilot.evaluation.tables import build_table

GOLDEN = Path(__file__).parent / "golden" / "eval"
JUDGES = ["fake-a", "fake-b", "fake-c"]
UPDATE = os.environ.get("MALC_UPDATE_GOLDEN") == "1"


@pytest.fixture(scope="module")
def engine(tmp_path_factory) -> ExperimentEngine:
    from mal_copilot.config import Settings
    from mal_copilot.storage.local import LocalBlobStore, MemoryDocumentStore
    from mal_copilot.storage.repository import LCORepository

    tmp = tmp_path_factory.mktemp("eval")
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        storage_backend="memory",
        local_data_dir=str(tmp),
        llm_provider="fake",
        max_retries=3,
        eval_expert_alignment="combined",
    )
    os.environ["MALC_GIT_COMMIT"] = "0" * 40
    e = ExperimentEngine(
        settings, LCORepository(MemoryDocumentStore()), LocalBlobStore(tmp / "b"), EvalStore(MemoryKV())
    )
    fake = {"factors": {"provider": ["fake"], "pipeline": ["copilot", "baseline"]}, "repetitions": 2}
    e.create("A-SYN", fake | {"judges": JUDGES}, "A-SYN")
    e.create("A-ROLE", {"factors": {"provider": ["fake"]}, "repetitions": 2, "judges": JUDGES}, "A-ROLE")
    e.create("A-CAL", {"judges": JUDGES}, "A-CAL")
    e.create("A-SEM", {"factors": {"provider": ["fake"]}, "repetitions": 1, "judges": JUDGES}, "A-SEM")
    e.create("B-ADH", {"cases": ["L1"], "repetitions": 2}, "B-ADH")
    e.create("B-OVR", {"cases": ["L1"], "repetitions": 1}, "B-OVR")
    for exp in ("A-SYN", "A-ROLE", "A-CAL", "A-SEM", "B-ADH", "B-OVR"):
        e.run(exp)
    yield e
    os.environ.pop("MALC_GIT_COMMIT", None)


def _normalise(text: str) -> str:
    return re.sub(r"manifest [0-9a-f]{12}", "manifest <hash>", text)


TABLES = [
    ("A", "A-SYN", "A-CAL", ["A-ROLE"]),
    ("B", "A-SEM", "A-CAL", None),
    ("C", "B-ADH", None, None),
    ("P", "B-ADH", None, None),
    ("D", "B-OVR", None, ["B-ADH"]),
]


@pytest.mark.parametrize(("table", "experiment", "rescored", "also"), TABLES)
@pytest.mark.parametrize("fmt", ["csv", "tex", "md"])
def test_tables_match_golden(engine, table, experiment, rescored, also, fmt):
    text = _normalise(build_table(engine, table, experiment, rescored, also=also).render(fmt))
    path = GOLDEN / f"table_{table.lower()}.{fmt}"
    if UPDATE or not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert text == path.read_text(encoding="utf-8")


def test_er2025_reference_rows_are_published_values(engine):
    rows = build_table(engine, "A", "A-SYN").rows
    assert rows[0][:4] == ["Base-LLM (ER 2025)", "–", "25", "6"]
    assert rows[1][:4] == ["MAL-LLM (ER 2025)", "–", "0", "1"]
    published = {r[0].split()[0]: r[-1] for r in build_table(engine, "B", "A-SEM").rows if r[3] == "F1"}
    # published ER 2025 F1: calibration column only (D-069)
    assert [published[t] for t in ("T1", "T2", "T3", "T4", "T5")] == ["0.72", "0.57", "0.70", "0.76", "0.50"]


def test_table_a_orders_baseline_role_fix_and_copilot(engine):
    """D-079: three rows per provider, the role fix from the companion experiment A-ROLE."""
    rows = build_table(engine, "A", "A-SYN", also=["A-ROLE"]).rows
    labels = [r[0] for r in rows if r[0].startswith("fake")]
    assert labels == [
        "fake · historical MAL-LLM",
        "fake · historical MAL-LLM, role fix",
        "fake · new stage 1",
    ]
    by = {r[0]: r for r in rows}
    assert by["fake · new stage 1"][1].endswith("/2") and by["fake · historical MAL-LLM"][1].endswith("/2")
    assert by["fake · new stage 1"][5] == "–"  # silent defects are a baseline check
    assert by["fake · historical MAL-LLM"][5] != "–"


def test_table_b_reports_every_judge_and_the_sign_agreement(engine):
    """D-079: a = ER 2025 output (A-CAL), b = historical prompt, c = copilot; per judge, no pooled value."""
    table = build_table(engine, "B", "A-SEM", "A-CAL")
    assert table.columns[4:9] == ["a: ER 2025 output", "b: historical prompt", "c: copilot", "b − a", "c − b"]
    t1_f1 = [r for r in table.rows if r[0].startswith("T1") and r[3] == "F1"]
    assert [r[2].split()[0] for r in t1_f1] == [*JUDGES, "sign"]
    for row in t1_f1[:-1]:
        assert row[9] == "1/1" and all(c != "–" for c in row[4:9]), row
    assert {r[3] for r in table.rows} == {"F1", "Precision", "Recall"}


def test_rescored_er_output_shows_the_validator_finding(engine):
    rows = {r[0]: r for r in build_table(engine, "A", "A-SYN", "A-CAL").rows}
    assert rows["MAL-LLM (ER 2025, re-scored)"][2] == "1"  # the mal-toolbox check fails on the ER output


def test_table_c_checks_the_pre_registered_hypothesis(engine):
    rows = build_table(engine, "C", "B-ADH").rows
    assert any(r[1].startswith("H1: full − artifact_only") for r in rows)


def test_table_d_names_the_criteria_of_the_override(engine):
    table = build_table(engine, "D", "B-OVR", also=["B-ADH"])
    (row,) = table.rows
    assert row[0] == "L1" and row[2] == "1/1"  # (i) never in a context or prompt
    assert row[-3] == "1/1"  # (iii) the replacement is cited


def test_paired_differences_between_context_modes(engine):
    records = current_records(engine, "B-ADH")
    diff = paired_differences(records, "cost", "input_tokens", "full", "artifact_only")
    assert diff["L1"].n == 2 and isinstance(diff["L1"].median, float) and diff["L1"].median > 0
    assert cell([UnitValue(1.0), UnitValue(3.0), UnitValue(None)]).median == 2.0


def test_export_is_deterministic_and_complete(engine):
    first, second = export_experiment(engine, "A-SYN"), export_experiment(engine, "A-SYN")
    assert first == second
    names = zipfile.ZipFile(io.BytesIO(first)).namelist()
    assert "A-SYN/manifest.json" in names and "A-SYN/csv/requirements.csv" in names
    assert any(n.startswith("A-SYN/runs/") for n in names) and any(
        n.startswith("A-SYN/recordings/") for n in names
    )
    assert any(n.startswith("A-SYN/judge_answers/") for n in names)
    assert len(names) == len(set(names))
    # paper table A with the ER 2025 rows, the reference itself and the judge status (D-067)
    archive = zipfile.ZipFile(io.BytesIO(first))
    expected = {
        "A-SYN/tables/A.csv",
        "A-SYN/tables/A.md",
        "A-SYN/tables/A.tex",
        "A-SYN/er2025_reference.json",
    }
    assert expected <= set(names)
    assert "(ER 2025)" in archive.read("A-SYN/tables/A.csv").decode()
    status = json.loads(archive.read("A-SYN/judge_status.json"))
    assert status and all(s["failed"] == 0 and s["valid"] > 0 for s in status.values())
