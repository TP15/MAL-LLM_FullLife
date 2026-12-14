"""WP7 M7: aggregation, tables A-C and the export, against golden files (fake provider and judges)."""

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
    e.create("Q1", fake | {"judges": JUDGES}, "Q1")
    e.create("Q2b", {"judges": JUDGES}, "Q2b")
    e.create("Q2", {"factors": {"provider": ["fake"]}, "repetitions": 1, "judges": JUDGES}, "Q2")
    e.create("Q6", {"cases": ["L1"], "repetitions": 2}, "Q6")
    for exp in ("Q1", "Q2b", "Q2", "Q6"):
        e.run(exp)
    yield e
    os.environ.pop("MALC_GIT_COMMIT", None)


def _normalise(text: str) -> str:
    return re.sub(r"manifest [0-9a-f]{12}", "manifest <hash>", text)


@pytest.mark.parametrize(
    ("table", "experiment", "rescored"), [("A", "Q1", "Q2b"), ("B", "Q2", "Q2b"), ("C", "Q6", None)]
)
@pytest.mark.parametrize("fmt", ["csv", "tex", "md"])
def test_tables_match_golden(engine, table, experiment, rescored, fmt):
    text = _normalise(build_table(engine, table, experiment, rescored).render(fmt))
    path = GOLDEN / f"table_{table.lower()}.{fmt}"
    if UPDATE or not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert text == path.read_text(encoding="utf-8")


def test_er2025_reference_rows_are_published_values(engine):
    rows = build_table(engine, "A", "Q1").rows
    assert rows[0][:6] == ["Base-LLM (ER 2025)", "–", "25", "6", "–", "80"]
    assert rows[1][:6] == ["MAL-LLM (ER 2025)", "–", "0", "1", "–", "255"]
    b = {r[0].split()[0]: r for r in build_table(engine, "B", "Q2").rows}
    # published ER 2025 F1: calibration column only (D-069)
    assert [b[t][-1] for t in ("T1", "T2", "T3", "T4", "T5")] == ["0.72", "0.57", "0.70", "0.76", "0.50"]


def test_table_b_decomposes_model_progress_and_method_gain(engine):
    """D-069: a = ER 2025 output (Q2b), b = historical prompt, c = copilot, same judges."""
    table = build_table(engine, "B", "Q2", "Q2b")
    assert table.columns[2:7] == ["a: ER 2025 output", "b: historical prompt", "c: copilot", "b − a (model)",
                                  "c − b (method)"]  # fmt: skip
    for row in table.rows:
        assert row[1] == "fake" and row[9] == "1/1"
        assert all(cell != "–" for cell in row[2:7]), row


def test_table_a_reports_the_first_attempt_compile_rate(engine):
    rows = {r[0]: r for r in build_table(engine, "A", "Q1").rows}
    assert rows["fake · new stage 1"][1].endswith("/2")
    assert rows["fake · historical MAL-LLM"][1].endswith("/2")


def test_rescored_er_output_shows_the_validator_finding(engine):
    rows = {r[0]: r for r in build_table(engine, "A", "Q1", "Q2b").rows}
    assert rows["MAL-LLM (ER 2025, re-scored)"][2] == "1"  # the mal-toolbox check fails on the ER output


def test_paired_differences_between_context_modes(engine):
    records = current_records(engine, "Q6")
    diff = paired_differences(records, "cost", "input_tokens", "full", "artifact_only")
    assert diff["L1"].n == 2 and isinstance(diff["L1"].median, float) and diff["L1"].median > 0
    assert cell([UnitValue(1.0), UnitValue(3.0), UnitValue(None)]).median == 2.0


def test_export_is_deterministic_and_complete(engine):
    first, second = export_experiment(engine, "Q1"), export_experiment(engine, "Q1")
    assert first == second
    names = zipfile.ZipFile(io.BytesIO(first)).namelist()
    assert "Q1/manifest.json" in names and "Q1/csv/requirements.csv" in names
    assert any(n.startswith("Q1/runs/") for n in names) and any(n.startswith("Q1/recordings/") for n in names)
    assert any(n.startswith("Q1/judge_answers/") for n in names)
    assert len(names) == len(set(names))
    # paper table A with the ER 2025 rows, the reference itself and the judge status (D-067)
    archive = zipfile.ZipFile(io.BytesIO(first))
    assert {"Q1/tables/A.csv", "Q1/tables/A.md", "Q1/tables/A.tex", "Q1/er2025_reference.json"} <= set(names)
    assert "(ER 2025)" in archive.read("Q1/tables/A.csv").decode()
    status = json.loads(archive.read("Q1/judge_status.json"))
    assert status and all(s["failed"] == 0 and s["valid"] > 0 for s in status.values())
