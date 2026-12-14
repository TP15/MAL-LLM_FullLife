"""Paper tables A-C (FR-30) as CSV, Markdown and LaTeX (booktabs).

Every number is computed by :mod:`.aggregate` from stored score records; the ER 2025 rows are the published
values of ``eval/cases/er2025_reference.json`` (read-only). Cells are ``median [min-max]`` over the
repetitions; judged values are the judge-matrix headline (mean of the other-family judges) with the range of
the single judges in parentheses. Every table carries the experiment, manifest hash and commit in its footer.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from mal_copilot.evaluation.aggregate import Cell, summary
from mal_copilot.evaluation.models import Condition, ExperimentDoc, ScoreRecord
from mal_copilot.evaluation.scoring import current_records

if TYPE_CHECKING:
    from mal_copilot.evaluation.experiments import ExperimentEngine

TableId = Literal["A", "B", "C"]
Format = Literal["csv", "md", "tex"]
DASH = "–"


@dataclass
class Table:
    id: str
    title: str
    columns: list[str]
    rows: list[list[str]]
    footer: list[str] = field(default_factory=list)

    def render(self, fmt: Format) -> str:
        return {"csv": self.csv, "md": self.markdown, "tex": self.latex}[fmt]()

    def csv(self) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(self.columns)
        writer.writerows(self.rows)
        for line in self.footer:
            writer.writerow([f"# {line}"])
        return buf.getvalue()

    def markdown(self) -> str:
        lines = [f"**Table {self.id}. {self.title}**", ""]
        lines.append("| " + " | ".join(self.columns) + " |")
        lines.append("|" + "|".join("---" for _ in self.columns) + "|")
        lines += ["| " + " | ".join(r) + " |" for r in self.rows]
        lines += ["", *(f"_{line}_  " for line in self.footer)]
        return "\n".join(lines).rstrip() + "\n"

    def latex(self) -> str:
        spec = "l" * min(2, len(self.columns)) + "r" * max(0, len(self.columns) - 2)
        out = [
            "\\begin{table}[t]",
            "\\centering",
            f"\\caption{{{_tex(self.title)}}}",
            f"\\label{{tab:eval-{self.id.lower()}}}",
            f"\\begin{{tabular}}{{{spec}}}",
            "\\toprule",
            " & ".join(_tex(c) for c in self.columns) + " \\\\",
            "\\midrule",
            *(" & ".join(_tex(c) for c in r) + " \\\\" for r in self.rows),
            "\\bottomrule",
            "\\end{tabular}",
            *(f"\\par\\footnotesize {_tex(line)}" for line in self.footer),
            "\\end{table}",
        ]
        return "\n".join(out) + "\n"


def _tex(text: str) -> str:
    for a, b in (
        ("\\", "\\textbackslash{}"),
        ("&", "\\&"),
        ("%", "\\%"),
        ("_", "\\_"),
        ("#", "\\#"),
        ("$", "\\$"),
        ("–", "--"),
        ("·", "$\\cdot$"),
    ):
        text = text.replace(a, b)
    return text


def _num(value: float | None, digits: int) -> str:
    if value is None:
        return DASH
    return f"{value:.{digits}f}"


def fmt(c: Cell | None, digits: int = 2, judges: bool = False) -> str:
    if c is None or c.median is None:
        return DASH
    if isinstance(c.median, str):
        return c.median
    text = _num(c.median, digits)
    if c.low is not None and c.high is not None and c.high != c.low:
        text += f" [{_num(c.low, digits)}{DASH}{_num(c.high, digits)}]"
    if judges and c.judge_low is not None and c.judge_high is not None:
        text += f" ({_num(c.judge_low, digits)}{DASH}{_num(c.judge_high, digits)})"
    return text


def footer(doc: ExperimentDoc, *notes: str) -> list[str]:
    m = doc.manifest
    return [f"Experiment {doc.id}; manifest {m.hash[:12]}; commit {m.commit or 'unknown'}.", *notes]


def _label(cond: Condition) -> str:
    pipeline = "new stage 1" if cond.pipeline == "copilot" else "historical MAL-LLM"
    return f"{cond.provider} · {pipeline}"


def _records(
    engine: ExperimentEngine, experiment_id: str | None, pilot: bool = False
) -> tuple[ExperimentDoc | None, list[ScoreRecord]]:
    if not experiment_id:
        return None, []
    return engine.get(experiment_id), current_records(engine, experiment_id, pilot)


PILOT_NOTE = (
    "Pilot units only (one case, one repetition per condition): a smoke test, not a result for the paper."
)


# ---- table A: case R ------------------------------------------------------------------------------------


def table_a(
    engine: ExperimentEngine, experiment_id: str, rescored_id: str | None = None, pilot: bool = False
) -> Table:
    doc, records = _records(engine, experiment_id, pilot)
    assert doc is not None
    columns = [
        "Method",
        "Compiles 1st attempt",
        "Syntax errors",
        "Semantic errors (strict)",
        "Semantic errors (lenient)",
        "Time [s]",
        "Lines",
        "Assets",
        "n",
    ]
    rows: list[list[str]] = []
    er = engine.cases.er2025()["table1"]["methods"]
    _, rescored = _records(engine, rescored_id)
    for m in er:
        rows.append(
            [
                f"{m['label']} (ER 2025)",
                DASH,
                str(m["published"]["syntax_errors"]),
                str(m["published"]["semantic_errors"]),
                DASH,
                str(m["time_seconds"]),
                DASH,
                DASH,
                "1",
            ]
        )
        if rescored:
            key = ("R", "er2025")
            unit_records = [r for r in rescored if r.unit_id == f"R|er2025:{m['id']}"]
            comp = summary(unit_records, "compiler", "errors").get(key)
            strict = summary(unit_records, "requirements", "semantic_errors_strict").get(key)
            lenient = summary(unit_records, "requirements", "semantic_errors_lenient").get(key)
            lines = summary(unit_records, "compiler", "lines").get(key)
            assets = summary(unit_records, "compiler", "assets").get(key)
            rows.append(
                [
                    f"{m['label']} (ER 2025, re-scored)",
                    DASH,
                    fmt(comp, 0),
                    fmt(strict, 1, True),
                    fmt(lenient, 1, True),
                    DASH,
                    fmt(lines, 0),
                    fmt(assets, 0),
                    "1",
                ]
            )
    cells = {
        name: summary(records, scorer, metric)
        for name, scorer, metric in (
            ("syntax", "compiler", "errors"),
            ("strict", "requirements", "semantic_errors_strict"),
            ("lenient", "requirements", "semantic_errors_lenient"),
            ("time", "cost", "latency_s"),
            ("lines", "compiler", "lines"),
            ("assets", "compiler", "assets"),
        )
    }
    for cond in doc.manifest.conditions:
        key = ("R", cond.id)
        n = cells["syntax"].get(key)
        rows.append(
            [
                _label(cond),
                share(records, "R", cond.id),
                fmt(cells["syntax"].get(key), 0),
                fmt(cells["strict"].get(key), 1, True),
                fmt(cells["lenient"].get(key), 1, True),
                fmt(cells["time"].get(key), 0),
                fmt(cells["lines"].get(key), 0),
                fmt(cells["assets"].get(key), 0),
                str(n.n if n else 0),
            ]
        )
    notes = [
        "ER 2025 rows: published values (Table 1 of ER 2025); human participants are not part of the "
        "evaluation (D-046).",
        "Compiles 1st attempt: runs whose first generated language passed the validator, of all runs "
        "(main measure: the baseline has a single call, D-069).",
        "Syntax errors of new rows: error diagnostics of the independent stage-1 validator on the final "
        "language. Semantic errors: 20 minus present requirements, judge-matrix headline (range of the "
        "single judges in parentheses). Time: summed model latency.",
    ]
    return Table(
        "A", "Case R: new stage 1 and historical MAL-LLM vs. ER 2025", columns, rows, footer(doc, *notes)
    )


# ---- table B: T1-T5 -------------------------------------------------------------------------------------


def table_b(
    engine: ExperimentEngine, experiment_id: str, rescored_id: str | None = None, pilot: bool = False
) -> Table:
    """ExPerT F1 as a decomposition (D-069): a = ER 2025 output, b = historical prompt with the new model,
    c = copilot with the new model; all three scored by the same judges. a -> b is the model progress,
    b -> c the method gain. The published ER 2025 F1 is calibration only (Q2b), never a comparison row."""
    doc, records = _records(engine, experiment_id, pilot)
    assert doc is not None
    columns = [
        "Technique",
        "Generator",
        "a: ER 2025 output",
        "b: historical prompt",
        "c: copilot",
        "b − a (model)",
        "c − b (method)",
        "Content c",
        "Style c",
        "n (b/c)",
        "F1 ER 2025 published (calibration)",
    ]
    _, rescored = _records(engine, rescored_id)
    f1 = summary(records, "expert", "f1")
    content = summary(records, "expert", "content")
    style = summary(records, "expert", "style")
    re_f1 = summary(rescored, "expert", "f1") if rescored else {}
    generators = sorted({(c.provider, c.model or "") for c in doc.manifest.conditions})
    rows = []
    for t in engine.cases.er2025()["table2"]["techniques"]:
        case = t["case_id"]
        label = f"{case} {t['attack_id']} {t['name']}"
        a = re_f1.get((case, "er2025"))
        for provider, model in generators or [("", "")]:
            pick = {
                c.pipeline: c.id
                for c in doc.manifest.conditions
                if (c.provider, c.model or "") == (provider, model)
            }
            b = f1.get((case, pick["baseline"])) if "baseline" in pick else None
            c = f1.get((case, pick["copilot"])) if "copilot" in pick else None
            key_c = (case, pick.get("copilot", ""))
            rows.append(
                [
                    label,
                    provider or DASH,
                    fmt(a, 2, True),
                    fmt(b, 2, True),
                    fmt(c, 2, True),
                    _delta(a, b),
                    _delta(b, c),
                    fmt(content.get(key_c)),
                    fmt(style.get(key_c)),
                    f"{b.n if b else 0}/{c.n if c else 0}",
                    f"{t['published']['f1']:.2f}",
                ]
            )
    notes = [
        "a: the stored ER 2025 output scored by the same judges (Q2b); b: the historical MAL-LLM prompt "
        "(baseline) with the generator of this row; c: the stage-1 copilot with the same generator.",
        "F1: judge-matrix headline (mean of the judges of the other families), median [range] over "
        "repetitions, single-judge range in parentheses. b − a and c − b: differences of the medians.",
        "F1 ER 2025 published: Table 2 of ER 2025, other judge procedure - for calibrating the judges "
        "against a (Q2b) only, not a comparison row.",
    ]
    return Table(
        "B",
        "MITRE techniques T1–T5: ExPerT F1, model progress and method gain",
        columns,
        rows,
        footer(doc, *notes),
    )


def _delta(before: Cell | None, after: Cell | None) -> str:
    if before is None or after is None:
        return DASH
    if not isinstance(before.median, (int, float)) or not isinstance(after.median, (int, float)):
        return DASH
    return f"{after.median - before.median:+.2f}"


# ---- table C: lifecycle cases ---------------------------------------------------------------------------


def table_c(engine: ExperimentEngine, experiment_id: str, pilot: bool = False) -> Table:
    doc, records = _records(engine, experiment_id, pilot)
    assert doc is not None
    columns = ["Case", "Condition", "Probes held", "Stages passed", "Type agreement", "Input tokens", "n"]
    held = summary(records, "probes", "held_share")
    passed = summary(records, "validity", "all_stages_passed")
    agreement = summary(records, "reference", "type_agreement")
    tokens = summary(records, "cost", "input_tokens")
    rows = []
    keys = sorted(set(held) | set(passed) | set(tokens))
    for key in keys:
        n = passed.get(key) or tokens.get(key)
        rows.append(
            [
                key[0],
                key[1],
                fmt(held.get(key)),
                fmt(passed.get(key)),
                fmt(agreement.get(key)),
                fmt(tokens.get(key), 0),
                str(n.n if n else 0),
            ]
        )
    probes_frozen = all(engine.cases.get(k[0]).spec.probes_frozen for k in keys) if keys else False
    notes = [
        "Probes held: share of applicable probes that hold; stages passed: share of units whose three stages "
        "and report passed their validators; median [range] over repetitions.",
    ]
    if not probes_frozen:
        notes.append("Probes are drafts (not frozen); values are preliminary.")
    return Table(
        "C",
        "Lifecycle cases: probes, pass rates, reference agreement and context size",
        columns,
        rows,
        footer(doc, *notes),
    )


def build_table(
    engine: ExperimentEngine,
    table: TableId,
    experiment_id: str,
    rescored_id: str | None = None,
    pilot: bool = False,
) -> Table:
    """``pilot`` shows the pilot units instead of the main units, marked in the footer."""
    if table == "A":
        t = table_a(engine, experiment_id, rescored_id, pilot)
    elif table == "B":
        t = table_b(engine, experiment_id, rescored_id, pilot)
    else:
        t = table_c(engine, experiment_id, pilot)
    if pilot:
        t.footer = [PILOT_NOTE, *t.footer]
    return t


def share(records: list[ScoreRecord], case_id: str, condition_id: str) -> str:
    """``k/n`` runs whose first language passed the validator (a run without a language counts as failed)."""
    rows = [
        r
        for r in records
        if r.scorer == "compiler" and r.case_id == case_id and r.condition_id == condition_id and not r.error
    ]
    if not rows:
        return DASH
    passed = sum(1 for r in rows if r.values.get("first_attempt_passed") is True)
    return f"{passed}/{len(rows)}"
