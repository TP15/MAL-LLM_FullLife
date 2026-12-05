"""WP7 M1: reference data of ER 2025 and the cases R, T1-T5."""

from __future__ import annotations

import json
import re

import pytest

from mal_copilot.evaluation.cases import CaseRegistry
from mal_copilot.evaluation.metrics import prf

REG = CaseRegistry()
REF = REG.er2025()
#: Published table-2 values that differ by 0.01 from the stored counts (reported to the owner).
KNOWN_DEVIATIONS = {"T3", "T4", "T5"}


def test_t1_metrics_match_er2025_table2() -> None:
    m = prf(60, 4, 43)
    assert (round(m.precision, 2), round(m.recall, 2), round(m.f1, 2)) == (0.58, 0.94, 0.72)


@pytest.mark.parametrize("row", REF["table2"]["techniques"], ids=lambda r: r["case_id"])
def test_stored_counts_reproduce_table2(row: dict) -> None:
    # counts recomputed from the raw ExPerT answer equal the stored counts ...
    raw = json.loads((REG.get(row["case_id"]).reference_path("expert_er2025") / "3b.json").read_text())
    assert tuple(len(v) for v in raw.values()) == (
        row["matched"],
        row["reference_only"],
        row["generated_only"],
    )
    # ... and the published values (where known) to two decimals
    m = prf(row["matched"], row["reference_only"], row["generated_only"])
    recomputed = (round(m.precision, 2), round(m.recall, 2), round(m.f1, 2))
    published = (row["published"]["precision"], row["published"]["recall"], row["published"]["f1"])
    if row["case_id"] in KNOWN_DEVIATIONS:  # documented in er2025_reference.json (table2.note)
        assert recomputed != published
        assert all(abs(x - y) <= 0.0101 for x, y in zip(recomputed, published, strict=True))
    else:
        assert recomputed == published
    assert row["content"] in ("LOW", "MEDIUM", "HIGH") and row["style"] in ("LOW", "MEDIUM", "HIGH")


def test_requirement_scores_consistent() -> None:
    catalogue = REG.get("R").catalogue
    assert [c["id"] for c in catalogue] == [f"REQ-{i}" for i in range(1, 21)]
    assert [c["id"] for c in catalogue if c["strict_name"]] == ["REQ-15"]
    by_id = {m["id"]: m for m in REF["table1"]["methods"]}
    assert by_id["mal_llm"]["requirements_present"] == 19 and by_id["base_llm"]["requirements_present"] == 14
    assert REF["pseudonymisation"]["mapping_confirmed"]
    for m in by_id.values():
        assert sum(m["items"].values()) == m["requirements_present"] == 20 - m["semantic_errors"]
        assert REG.get("R").has_reference(m["id"])
        assert m["published"]["semantic_errors"] == m["semantic_errors"]  # table 1 of ER 2025


def test_cases_registered() -> None:
    assert {"R", "T1", "T2", "T3", "T4", "T5"} <= set(REG.ids())
    for case_id in ("T1", "T2", "T3", "T4", "T5"):
        case = REG.get(case_id)
        assert case.spec.kind == "stage1_reference" and case.spec.technique is not None
        assert case.input_text("prompt").startswith("Generate a MAL")
        assert case.reference_text("reference_language").strip()


def test_no_participant_names_in_case_files() -> None:
    """NFR-6: the R references are pseudonymised (only P1-P6)."""
    for path in REG.get("R").root.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            assert not re.search(r"(?i)org\.mal-lang\.thomas", text)
            assert re.match(
                r"^(P[1-6](_corrected)?|mal_llm|base_llm(_corrected)?|catalogue|incident_report|case)\.",
                path.name,
            ), path.name
