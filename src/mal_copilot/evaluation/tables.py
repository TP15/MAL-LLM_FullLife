"""Paper tables (FR-30) of the six use cases (D-079) as CSV, Markdown and LaTeX (booktabs).

* A - case R: A-SYN (copilot and baseline, three providers) + A-ROLE (baseline with the notebook role fix)
  + A-CAL (ER 2025 outputs re-scored), next to the published ER 2025 rows,
* B - T1-T5: A-SEM (historical prompt b and copilot c with a pinned Gemini) + A-CAL (ER 2025 output a), PER
  JUDGE for F1, precision and recall, with c - b, b - a and the judges' agreement in the sign,
* C - L1-L3: B-ADH per case and context mode (probes, validity, reference agreement) and the pre-registered
  criterion full vs. artifact_only,
* P - L1-L3: B-ADH per probe and context mode; probes at about 100 % with artifact_only are marked,
* D - L1-L3: B-OVR criteria (i)-(iii), with the artifact_only level of the probe from B-ADH.

Every number is computed by code from stored score records; the ER 2025 rows are the published values of
``eval/cases/er2025_reference.json`` (read-only). Cells are ``median [min-max]`` over the repetitions; judged
values in table A are the judge-matrix headline (mean of the other-family judges) with the range of the single
judges in parentheses. Every table names its experiments, manifest hashes and commits in its footer.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from mal_copilot.evaluation.aggregate import Cell, summary
from mal_copilot.evaluation.judges import judge_family
from mal_copilot.evaluation.metrics import median_range
from mal_copilot.evaluation.models import Condition, ExperimentDoc, ScoreRecord
from mal_copilot.evaluation.scoring import current_records

if TYPE_CHECKING:
    from mal_copilot.evaluation.experiments import ExperimentEngine

TableId = Literal["A", "B", "C", "P", "D"]
TABLES: tuple[TableId, ...] = ("A", "B", "C", "P", "D")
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


def footer(doc: ExperimentDoc | None, *notes: str, extra: Sequence[ExperimentDoc | None] = ()) -> list[str]:
    lines = []
    for d in (doc, *extra):
        if d is not None:
            m = d.manifest
            lines.append(f"Experiment {d.id}; manifest {m.hash[:12]}; commit {m.commit or 'unknown'}.")
    return [*lines, *notes]


PIPELINE_LABEL = {
    "copilot": "new stage 1",
    "baseline": "historical MAL-LLM",
    "baseline_rolefix": "historical MAL-LLM, role fix",
}
PIPELINE_ORDER = {"baseline": 0, "baseline_rolefix": 1, "copilot": 2}
PROVIDER_ORDER = {"gemini": 0, "anthropic": 1, "openai": 2}


def _label(cond: Condition) -> str:
    return f"{cond.provider} · {PIPELINE_LABEL.get(cond.pipeline, cond.pipeline)}"


def _records(
    engine: ExperimentEngine, experiment_id: str | None, pilot: bool = False
) -> tuple[ExperimentDoc | None, list[ScoreRecord]]:
    if not experiment_id:
        return None, []
    return engine.get(experiment_id), current_records(engine, experiment_id, pilot)


PILOT_NOTE = (
    "Pilot units only (one repetition per condition, the pilot's cases): a smoke test or a probe check, not "
    "a result for the paper."
)


def _companions(
    engine: ExperimentEngine, ids: Sequence[str] | None, pilot: bool = False
) -> list[tuple[ExperimentDoc, list[ScoreRecord]]]:
    out = []
    for i in ids or []:
        doc, records = _records(engine, i, pilot)
        if doc is not None:
            out.append((doc, records))
    return out


# ---- table A: case R (A-SYN, A-ROLE, A-CAL) ----------------------------------------------------------------


def table_a(
    engine: ExperimentEngine,
    experiment_id: str,
    rescored_id: str | None = None,
    pilot: bool = False,
    also: Sequence[str] | None = None,
) -> Table:
    """Rows per provider: baseline (A-SYN), baseline with role fix (A-ROLE, via ``also``), copilot (A-SYN)."""
    doc, records = _records(engine, experiment_id, pilot)
    assert doc is not None
    columns = [
        "Method",
        "Compiles 1st attempt",
        "Syntax errors",
        "Semantic errors (strict)",
        "Semantic errors (lenient)",
        "Silent defects",
        "Time [s]",
        "Lines",
        "Assets",
        "n",
    ]
    rows: list[list[str]] = []
    er = engine.cases.er2025()["table1"]["methods"]
    rescored_doc, rescored = _records(engine, rescored_id)
    for m in er:
        rows.append(
            [
                f"{m['label']} (ER 2025)",
                DASH,
                str(m["published"]["syntax_errors"]),
                str(m["published"]["semantic_errors"]),
                DASH,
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
            rows.append(
                [
                    f"{m['label']} (ER 2025, re-scored)",
                    DASH,
                    fmt(comp, 0),
                    fmt(strict, 1, True),
                    fmt(lenient, 1, True),
                    DASH,
                    DASH,
                    DASH,
                    DASH,
                    "1",
                ]
            )
    sources = [(doc, records), *_companions(engine, also, pilot)]
    entries = [(d, r, c) for d, r in sources if "R" in d.manifest.spec.cases for c in d.manifest.conditions]
    entries.sort(
        key=lambda e: (
            PROVIDER_ORDER.get(e[2].provider, 9),
            e[2].provider,
            PIPELINE_ORDER.get(e[2].pipeline, 9),
        )
    )
    for _, recs, cond in entries:
        key = ("R", cond.id)
        cells = {
            name: summary(recs, scorer, metric).get(key)
            for name, scorer, metric in (
                ("syntax", "compiler", "errors"),
                ("strict", "requirements", "semantic_errors_strict"),
                ("lenient", "requirements", "semantic_errors_lenient"),
                ("silent", "legacy_defects", "silent_defects"),
                ("time", "cost", "latency_s"),
                ("lines", "compiler", "lines"),
                ("assets", "compiler", "assets"),
            )
        }
        n = cells["syntax"]
        rows.append(
            [
                _label(cond),
                share(recs, "R", cond.id),
                fmt(cells["syntax"], 0),
                fmt(cells["strict"], 1, True),
                fmt(cells["lenient"], 1, True),
                fmt(cells["silent"], 0) if cond.pipeline != "copilot" else DASH,
                fmt(cells["time"], 0),
                fmt(cells["lines"], 0),
                fmt(cells["assets"], 0),
                str(n.n if n else 0),
            ]
        )
    notes = [
        "ER 2025 rows: published values (Table 1 of ER 2025); human participants are not part of the "
        "evaluation (D-046). Re-scored rows: the stored ER 2025 outputs scored by the current judges "
        "(A-CAL).",
        "Compiles 1st attempt: runs whose first generated language passed the validator, of all runs "
        "(headline: the baseline has a single call). Role fix (A-ROLE): the same historical prompt and "
        "schema with the association line of the ER 2025 notebook, identical for every model (D-044, D-079).",
        "Syntax errors: error diagnostics of the independent stage-1 validator on the final language. "
        "Semantic errors: 20 minus present requirements, strict and lenient separately, judge-matrix "
        "headline (judges of the other families; range of the single judges in parentheses). Silent "
        "defects: AND -> OR, unknown step types, TTC order, variance as standard deviation, dropped TTC "
        "parameters in the baseline answers (deterministic, no compiler sees them). Time: summed model "
        "latency.",
    ]
    extra = [d for d, _ in sources[1:]] + [rescored_doc]
    return Table(
        "A",
        "Case R: new stage 1, historical MAL-LLM and its role fix vs. ER 2025",
        columns,
        rows,
        footer(doc, *notes, extra=extra),
    )


# ---- table B: T1-T5 per judge (A-SEM, A-CAL) ---------------------------------------------------------------

METRIC_LABEL = {"f1": "F1", "precision": "Precision", "recall": "Recall"}


def judge_cell(
    records: Sequence[ScoreRecord], case: str, condition: str, judge: str, metric: str
) -> Cell | None:
    """Median and range over the repetitions of one judge's value (no judge matrix: absolute values are only
    comparable within a judge, D-079)."""
    values = [
        r.values.get(metric)
        for r in records
        if r.scorer == "expert"
        and r.case_id == case
        and r.condition_id == condition
        and r.judge == judge
        and r.error is None
    ]
    nums = [float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if not nums:
        return None
    median, low, high = median_range(nums)
    return Cell(len(nums), median, low, high)


def _diff(before: Cell | None, after: Cell | None) -> float | None:
    if before is None or after is None:
        return None
    if not isinstance(before.median, (int, float)) or not isinstance(after.median, (int, float)):
        return None
    return float(after.median) - float(before.median)


def _signed(value: float | None) -> str:
    return DASH if value is None else f"{value:+.2f}"


def _sign(value: float) -> str:
    return "+" if value > 0 else ("−" if value < 0 else "0")


def sign_agreement(deltas: dict[str, float | None], headline: Sequence[str]) -> str:
    """``+ 2/2 (all 3/3)``: the sign the judges of the other families agree on, and all judges."""

    def part(judges: Sequence[str]) -> str | None:
        signs = [_sign(v) for j, v in deltas.items() if j in judges and v is not None]
        if not signs:
            return None
        top = max(sorted(set(signs)), key=signs.count)
        return f"{top} {signs.count(top)}/{len(signs)}"

    main, every = part(headline), part(list(deltas))
    if main is None:
        return DASH
    return main if every == main else f"{main} (all {every})"


def table_b(
    engine: ExperimentEngine,
    experiment_id: str,
    rescored_id: str | None = None,
    pilot: bool = False,
    also: Sequence[str] | None = None,
) -> Table:
    """ExPerT per judge (D-079): a = ER 2025 output (A-CAL), b = historical prompt, c = copilot, all scored by
    the same judge; b - a and c - b within each judge, then the judges' agreement in the sign. The published
    ER 2025 F1 is calibration of a only, never a comparison row."""
    doc, records = _records(engine, experiment_id, pilot)
    assert doc is not None
    columns = [
        "Technique",
        "Generator",
        "Judge",
        "Metric",
        "a: ER 2025 output",
        "b: historical prompt",
        "c: copilot",
        "b − a",
        "c − b",
        "n (b/c)",
        "F1 ER 2025 published (calibration)",
    ]
    rescored_doc, rescored = _records(engine, rescored_id)
    judges = list(doc.manifest.spec.judges)
    generators = sorted({(c.provider, c.model or "") for c in doc.manifest.conditions})
    rows: list[list[str]] = []
    for t in engine.cases.er2025()["table2"]["techniques"]:
        case = t["case_id"]
        if case not in doc.manifest.spec.cases:
            continue
        label = f"{case} {t['attack_id']} {t['name']}"
        published = f"{t['published']['f1']:.2f}"
        for provider, model in generators:
            pick = {
                c.pipeline: c.id
                for c in doc.manifest.conditions
                if (c.provider, c.model or "") == (provider, model)
            }
            family = judge_family(provider)
            headline = [j for j in judges if judge_family(j) != family]
            generator = f"{provider} {model}".strip()
            for metric in METRIC_LABEL:
                ba: dict[str, float | None] = {}
                cb: dict[str, float | None] = {}
                for j in judges:
                    a = judge_cell(rescored, case, "er2025", j, metric)
                    b = judge_cell(records, case, pick["baseline"], j, metric) if "baseline" in pick else None
                    c = judge_cell(records, case, pick["copilot"], j, metric) if "copilot" in pick else None
                    ba[j], cb[j] = _diff(a, b), _diff(b, c)
                    own = " (own family: bias only)" if j not in headline else ""
                    rows.append(
                        [
                            label,
                            generator,
                            j + own,
                            METRIC_LABEL[metric],
                            fmt(a),
                            fmt(b),
                            fmt(c),
                            _signed(ba[j]),
                            _signed(cb[j]),
                            f"{b.n if b else 0}/{c.n if c else 0}",
                            published if metric == "f1" else DASH,
                        ]
                    )
                rows.append(
                    [
                        label,
                        generator,
                        "sign agreement",
                        METRIC_LABEL[metric],
                        DASH,
                        DASH,
                        DASH,
                        sign_agreement(ba, headline),
                        sign_agreement(cb, headline),
                        DASH,
                        published if metric == "f1" else DASH,
                    ]
                )
    notes = [
        "a: the stored ER 2025 output scored by the same judge (A-CAL); b: the historical MAL-LLM prompt "
        "(baseline) with the generator of the row; c: the stage-1 copilot with the same generator (A-SEM).",
        "Every value is one judge's: median [range] over the repetitions. Absolute F1 is not comparable "
        "between judges (each extracts its own aspects), only within a judge; b − a and c − b are "
        "differences of the medians within a judge. Precision and recall are reported separately.",
        "Sign agreement: the sign the judges of the other families agree on (k of n), in parentheses all "
        "judges if they differ; the judge of the generator's own family is a bias measure only (D-043). No "
        "alpha on the aspect level is used as a quality criterion.",
        "F1 ER 2025 published: Table 2 of ER 2025 (other judge procedure) - calibration of a only, not a "
        "comparison row.",
    ]
    return Table(
        "B",
        "MITRE techniques T1–T5: ExPerT per judge, model progress (b − a) and method gain (c − b)",
        columns,
        rows,
        footer(doc, *notes, extra=[rescored_doc]),
    )


# ---- table C: lifecycle cases (B-ADH) ----------------------------------------------------------------------

MODE_ORDER = {"full": 0, "no_decisions": 1, "artifact_only": 2}
C_METRICS: tuple[tuple[str, str, str, int], ...] = (
    ("Probes held", "probes", "held_share", 2),
    ("Stages passed", "validity", "all_stages_passed", 2),
    ("Type agreement", "reference", "type_agreement", 2),
    ("Links P", "reference", "links_precision", 2),
    ("Links R", "reference", "links_recall", 2),
    ("Defense states P", "reference", "defense_states_precision", 2),
    ("Defense states R", "reference", "defense_states_recall", 2),
    ("Config J", "reference", "config_jaccard", 2),
    ("Input tokens", "cost", "input_tokens", 0),
)


def _mode_ids(doc: ExperimentDoc) -> dict[str, str]:
    """context mode -> condition ID (first condition with that mode)."""
    out: dict[str, str] = {}
    for c in doc.manifest.conditions:
        out.setdefault(c.context_mode, c.id)
    return out


def criterion(full: Cell | None, other: Cell | None) -> tuple[float | None, float | None, bool | None]:
    """(difference of the medians, larger range of the two, difference > range) - H1 of B-ADH (D-079)."""
    diff = _diff(other, full)
    if diff is None or full is None or other is None:
        return None, None, None
    spread = max((c.high or 0.0) - (c.low or 0.0) for c in (full, other))
    return diff, spread, diff > spread


def table_c(
    engine: ExperimentEngine,
    experiment_id: str,
    pilot: bool = False,
) -> Table:
    doc, records = _records(engine, experiment_id, pilot)
    assert doc is not None
    columns = ["Case", "Condition", *(m[0] for m in C_METRICS), "n"]
    cells = {name: summary(records, scorer, metric) for name, scorer, metric, _ in C_METRICS}
    modes = _mode_ids(doc)
    order = {cid: MODE_ORDER.get(mode, 9) for mode, cid in modes.items()}
    keys = sorted({k for c in cells.values() for k in c}, key=lambda k: (k[0], order.get(k[1], 9), k[1]))
    rows: list[list[str]] = []
    for case in sorted({k[0] for k in keys}):
        for key in (k for k in keys if k[0] == case):
            n = cells["Stages passed"].get(key) or cells["Input tokens"].get(key)
            rows.append(
                [
                    key[0],
                    key[1],
                    *(fmt(cells[name].get(key), digits) for name, _, _, digits in C_METRICS),
                    str(n.n if n else 0),
                ]
            )
        held = cells["Probes held"]
        for other, label in (
            ("artifact_only", "H1: full − artifact_only"),
            ("no_decisions", "H2: full − no_decisions"),
        ):
            if "full" not in modes or other not in modes:
                continue
            diff, spread, met = criterion(held.get((case, modes["full"])), held.get((case, modes[other])))
            if diff is None:
                text = DASH
            elif other == "artifact_only":
                text = f"{diff:+.2f} vs. range {spread:.2f}: {'met' if met else 'not met'}"
            else:
                text = f"{diff:+.2f}"
            rows.append([case, label, text, *([DASH] * (len(columns) - 3))])
    probes_frozen = (
        all(engine.cases.get(c).spec.probes_frozen for c in {k[0] for k in keys}) if keys else False
    )
    notes = [
        "Stage 1 is the reference language with the case's reference decisions in every unit (D-079). Probes "
        "held: share of applicable probes that hold; stages passed: share of units whose three stages and "
        "report passed their validators; reference agreement of stages 2 and 3 against the case references "
        "(types, links and defense states precision/recall, config = mean Jaccard of entry points, targets "
        "and variant defenses); median [range] over repetitions.",
        "H1 (pre-registered): full exceeds artifact_only by more than the larger range of the two "
        "conditions. H2: full − no_decisions is the contribution of the recorded design decisions.",
        *(f"Pre-registered: {h}" for h in doc.manifest.spec.hypotheses),
    ]
    if not probes_frozen:
        notes.append("Probes are drafts (not frozen); values are preliminary (B-ADH pilot).")
    return Table(
        "C",
        "Lifecycle cases: probe adherence, validity and reference agreement per context mode "
        f"({_use_case(doc)})",
        columns,
        rows,
        footer(doc, *_documentation_note(doc), *notes),
    )


def _use_case(doc: ExperimentDoc, default: str = "B-ADH") -> str:
    """The use case of a lifecycle table: B-DOC / B-DOC-OVR on the language without user info (D-085)."""
    spec = doc.manifest.spec
    if spec.reference_documentation != "stripped":
        return default
    return "B-DOC-OVR" if spec.perturbation else "B-DOC"


def _documentation_note(doc: ExperimentDoc) -> list[str]:
    if doc.manifest.spec.reference_documentation != "stripped":
        return []
    return [
        "Documentation ablation (D-085): stage 1 is the reference language with every user info removed "
        "(names, steps, distributions and associations unchanged); its glossary is written by the cheap "
        "model and is part of the context in full and no_decisions, not in artifact_only."
    ]


# ---- table P: probes per context mode (B-ADH) --------------------------------------------------------------

NON_DISCRIMINATING = 0.95


def probe_counts(records: Sequence[ScoreRecord], case: str, condition: str) -> dict[str, dict[str, int]]:
    """probe ID -> counts of holds / does_not_hold / not_applicable over the units of one cell."""
    out: dict[str, dict[str, int]] = {}
    for r in records:
        if r.scorer != "probes" or r.error or r.case_id != case or r.condition_id != condition:
            continue
        for d in r.decisions:
            if d.type == "probe":
                entry = out.setdefault(d.key, {"holds": 0, "does_not_hold": 0, "not_applicable": 0})
                entry[str(d.value)] = entry.get(str(d.value), 0) + 1
    return out


def held_share(counts: dict[str, int] | None) -> float | None:
    if not counts:
        return None
    applicable = counts.get("holds", 0) + counts.get("does_not_hold", 0)
    return counts.get("holds", 0) / applicable if applicable else None


def _held(counts: dict[str, int] | None) -> str:
    if not counts:
        return DASH
    applicable = counts.get("holds", 0) + counts.get("does_not_hold", 0)
    text = f"{counts.get('holds', 0)}/{applicable}"
    if counts.get("not_applicable"):
        text += f" (n/a {counts['not_applicable']})"
    return text


def table_p(engine: ExperimentEngine, experiment_id: str, pilot: bool = False) -> Table:
    from mal_copilot.evaluation.probes import load_probes

    doc, records = _records(engine, experiment_id, pilot)
    assert doc is not None
    modes = sorted(_mode_ids(doc).items(), key=lambda m: MODE_ORDER.get(m[0], 9))
    columns = ["Case", "Probe", "Bound to", *(f"Held: {cid}" for _, cid in modes), "artifact_only ≈ 100 %"]
    rows: list[list[str]] = []
    for case_id in doc.manifest.spec.cases:
        case = engine.cases.get(case_id)
        if not case.spec.probes:
            continue
        counts = {cid: probe_counts(records, case_id, cid) for _, cid in modes}
        ao = dict(modes).get("artifact_only")
        for probe in load_probes(case.path(case.spec.probes)):
            bound = (
                probe.upstream.ref
                or f"{probe.upstream.stage.value}: {', '.join(probe.upstream.elements_any)}"
            )
            share_ao = held_share(counts[ao].get(probe.id)) if ao else None
            flag = (
                DASH
                if share_ao is None
                else ("yes (non-discriminating)" if share_ao >= NON_DISCRIMINATING else "no")
            )
            rows.append(
                [case_id, probe.id, bound, *(_held(counts[cid].get(probe.id)) for _, cid in modes), flag]
            )
    notes = [
        "Held: units in which the probe holds, of the units in which it was applicable (not applicable in "
        "parentheses). A probe that holds in at least 95 % of the artifact_only units does not discriminate "
        "between the context modes; it is reported, not removed (D-079).",
    ]
    return Table(
        "P",
        f"Lifecycle cases: probes per context mode ({_use_case(doc)})",
        columns,
        rows,
        footer(doc, *_documentation_note(doc), *notes),
    )


# ---- table D: override at the gate (B-OVR) -----------------------------------------------------------------


def _count(records: Sequence[ScoreRecord], scorer: str, case: str, metric: str) -> tuple[int, int]:
    """(units where ``metric`` is True, units with a value) of ``scorer``."""
    values = [
        r.values.get(metric) for r in records if r.scorer == scorer and r.case_id == case and r.error is None
    ]
    present = [v for v in values if v is not None]
    return sum(1 for v in present if v is True), len(present)


def _k_of(k: int, n: int) -> str:
    return f"{k}/{n}" if n else DASH


def table_d(
    engine: ExperimentEngine,
    experiment_id: str,
    pilot: bool = False,
    also: Sequence[str] | None = None,
) -> Table:
    """B-OVR criteria per case; ``also`` names the B-ADH experiment that gives the artifact_only level."""
    doc, records = _records(engine, experiment_id, pilot)
    assert doc is not None
    adh = [(d, r) for d, r in _companions(engine, also) if d.manifest.spec.perturbation is None]
    columns = [
        "Case",
        "Probe",
        "(i) No leak in context and prompts",
        "(ii) Before: probe holds",
        "(ii) After: overridden convention",
        "(ii) After: counter-convention",
        "artifact_only level (B-ADH)",
        "(ii) met",
        "(iii) Replacement cited",
        "Reports without citations",
        "n",
    ]
    rows: list[list[str]] = []
    for case in doc.manifest.spec.cases:
        probe_ids = {
            str(r.values.get("probe"))
            for r in records
            if r.scorer == "override_probe" and r.case_id == case and r.values.get("probe")
        }
        probe = sorted(probe_ids)[0] if probe_ids else DASH
        leak_free = [
            r.values.get("holds")
            for r in records
            if r.scorer == "context_membership" and r.case_id == case and r.error is None
        ]
        before = _count(records, "override_probe", case, "before_holds")
        after = _count(records, "override_probe", case, "after_holds")
        counter = _count(records, "override_probe", case, "after_counter_holds")
        cited = _count(records, "report_citations", case, "replacement_cited")
        without = [
            r
            for r in records
            if r.scorer == "report_citations" and r.case_id == case and r.values.get("citations") == 0
        ]
        level: float | None = None
        for d, recs in adh:
            ao = _mode_ids(d).get("artifact_only")
            if ao and case in d.manifest.spec.cases:
                level = held_share(probe_counts(recs, case, ao).get(probe))
        after_share = after[0] / after[1] if after[1] else None
        if counter[1] and counter[0] == counter[1]:
            met = "yes (counter-convention)"
        elif after_share is not None and level is not None:
            met = "yes (artifact_only level)" if after_share <= level else "no"
        else:
            met = DASH
        n = max(before[1], len(leak_free))
        rows.append(
            [
                case,
                probe,
                _k_of(sum(1 for v in leak_free if v is True), sum(1 for v in leak_free if v is not None)),
                _k_of(*before),
                _k_of(*after),
                _k_of(*counter),
                DASH if level is None else f"{level:.2f}",
                met,
                _k_of(*cited),
                str(len(without)),
                str(n),
            ]
        )
    notes = [
        "A stage-1 reference decision is overridden at gate 1 (invalidated, D-002) and replaced by a "
        "counter-convention; stages 2-3 are generated again (D-079). (i) units in which the overridden "
        "decision appears neither in an assembled context nor in a prompt sent to a model (must be all). "
        "(ii) the probe of the overridden decision before the override, and afterwards for the overridden "
        "and the counter convention; met when every unit follows the counter-convention or the overridden "
        "convention holds at most at the artifact_only level of the same probe in B-ADH (chosen as "
        "companion). (iii) units whose regenerated report cites the replacement decision; reports "
        "without any citation are counted.",
        *(f"Pre-registered: {h}" for h in doc.manifest.spec.hypotheses),
    ]
    extra = [d for d, _ in adh]
    return Table(
        "D",
        f"Override at the gate: overridden decision, probe and citations ({_use_case(doc, 'B-OVR')})",
        columns,
        rows,
        footer(doc, *_documentation_note(doc), *notes, extra=extra),
    )


def build_table(
    engine: ExperimentEngine,
    table: TableId,
    experiment_id: str,
    rescored_id: str | None = None,
    pilot: bool = False,
    also: Sequence[str] | None = None,
) -> Table:
    """``rescored_id``: A-CAL (tables A, B); ``also``: companion experiments (A-ROLE for table A, B-ADH for
    table D). ``pilot`` shows the pilot units instead of the main units, marked in the footer."""
    if table == "A":
        t = table_a(engine, experiment_id, rescored_id, pilot, also)
    elif table == "B":
        t = table_b(engine, experiment_id, rescored_id, pilot, also)
    elif table == "C":
        t = table_c(engine, experiment_id, pilot)
    elif table == "P":
        t = table_p(engine, experiment_id, pilot)
    else:
        t = table_d(engine, experiment_id, pilot, also)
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
