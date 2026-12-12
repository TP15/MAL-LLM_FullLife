"""Analyst report: schema, validator and renderer (WP5 M8).

The report copilot writes *prose only*. Two mechanisms keep it honest:

1. **Numbers via placeholders.** Every quantitative statement must use ``{{metric:<key>}}`` with a
   key from the deterministic metrics (:mod:`.metrics`). The renderer substitutes the values. Prose
   containing digits outside placeholders, decision/question IDs, instance IDs and variant names is
   rejected (``REPORT_RAW_NUMBER``).
2. **Checked citations.** Each paragraph may cite design decisions. A cited decision must exist,
   be active, and belong to the decisions *linked* to the target the paragraph is about
   (:mod:`.linking`); otherwise ``REPORT_UNLINKED_DECISION`` / ``REPORT_INVALID_DECISION``.

Validator codes: ``REPORT_UNKNOWN_METRIC``, ``REPORT_RAW_NUMBER``, ``REPORT_INVALID_DECISION``,
``REPORT_UNLINKED_DECISION``, ``REPORT_UNKNOWN_TARGET``, ``REPORT_EMPTY``.
"""

from __future__ import annotations

import html
import re
from typing import Any

from pydantic import BaseModel, Field

from mal_copilot.lco.models import Diagnostic, LifecycleContext, Severity, ValidationResult
from mal_copilot.stages.stage3_sim.metrics import format_metric
from mal_copilot.storage.base import sha256_hex

PLACEHOLDER = re.compile(r"\{\{metric:([^}]+)\}\}")
_IDS = re.compile(r"\b[DQG]-\d+\b")


class Paragraph(BaseModel):
    text: str = Field(description="Prose. Numbers ONLY as {{metric:<key>}} placeholders.")
    about_target: str | None = Field(default=None, description="Target key the paragraph explains, if any.")
    cited_decisions: list[str] = Field(default_factory=list, description="Decision IDs, e.g. D-003.")


class Section(BaseModel):
    title: str
    paragraphs: list[Paragraph]


class AnalystReport(BaseModel):
    title: str
    sections: list[Section]


def _d(code: str, message: str, location: str) -> Diagnostic:
    return Diagnostic(severity=Severity.ERROR, code=code, message=message, location=location)


class ReportValidator:
    name = "report"

    def __init__(
        self,
        lco: LifecycleContext,
        metrics: dict[str, Any],
        findings: dict[str, Any],
        allowed_tokens: set[str],
    ) -> None:
        self.lco = lco
        self.flat = metrics["flat"]
        self.findings = findings
        # Identifiers that may legitimately contain digits (instance ids, variant names, targets).
        self.allowed = sorted(allowed_tokens, key=len, reverse=True)

    def _strip(self, text: str) -> str:
        text = PLACEHOLDER.sub(" ", text)
        text = _IDS.sub(" ", text)
        for token in self.allowed:
            text = text.replace(token, " ")
        return text

    def check(self, report: AnalystReport) -> list[Diagnostic]:
        found: list[Diagnostic] = []
        if not any(s.paragraphs for s in report.sections):
            found.append(_d("REPORT_EMPTY", "the report has no paragraphs", "sections"))
        all_linked = {d for f in self.findings.values() for d in f["decisions"]}
        for i, section in enumerate(report.sections):
            for j, paragraph in enumerate(section.paragraphs):
                loc = f"sections[{i}].paragraphs[{j}]"
                for key in PLACEHOLDER.findall(paragraph.text):
                    if key not in self.flat:
                        found.append(_d("REPORT_UNKNOWN_METRIC", f"unknown metric '{key}'", loc))
                if re.search(r"\d", self._strip(paragraph.text + " " + section.title)):
                    found.append(_d("REPORT_RAW_NUMBER", "digits outside {{metric:...}} placeholders", loc))
                linked = all_linked
                if paragraph.about_target is not None:
                    if paragraph.about_target not in self.findings:
                        found.append(
                            _d("REPORT_UNKNOWN_TARGET", f"unknown target '{paragraph.about_target}'", loc)
                        )
                        continue
                    linked = set(self.findings[paragraph.about_target]["decisions"])
                for decision_id in paragraph.cited_decisions:
                    decision = self.lco.decision(decision_id)
                    if decision is None or decision.status != "active":
                        found.append(
                            _d(
                                "REPORT_INVALID_DECISION",
                                f"{decision_id} does not exist or is invalidated",
                                loc,
                            )
                        )
                    elif decision_id not in linked:
                        found.append(
                            _d(
                                "REPORT_UNLINKED_DECISION",
                                f"{decision_id} is not linked to the explained finding",
                                loc,
                            )
                        )
        return found

    def validate(self, report: AnalystReport, artifact_bytes: bytes) -> ValidationResult:
        return ValidationResult.from_diagnostics(
            self.name, "1.0", sha256_hex(artifact_bytes), self.check(report)
        )


def render_markdown(
    report: AnalystReport,
    metrics: dict[str, Any],
    findings: dict[str, Any],
    lco: LifecycleContext,
    links: bool = True,
) -> str:
    """Substitute placeholders and append deterministic tables (metrics, linked decisions).

    ``links=False`` renders only the numbers (user study E5, task 4a, D-054): the metrics table and the
    frequent attack paths, without the copilot's explanations and without any design decision. The stored
    report and its validation are unchanged.
    """

    def fill(text: str) -> str:
        return PLACEHOLDER.sub(lambda m: format_metric(m.group(1), metrics["flat"].get(m.group(1))), text)

    lines = [f"# {report.title}", ""]
    for section in report.sections if links else []:
        lines += [f"## {section.title}", ""]
        for p in section.paragraphs:
            cite = f" [{', '.join(p.cited_decisions)}]" if p.cited_decisions else ""
            lines += [fill(p.text) + cite, ""]

    lines += [
        "## Appendix A - Simulation metrics (computed deterministically)",
        "",
        "| Variant | Target | P(success) | Mean TTC | Median | P10 | P90 | Δ P(success) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for variant, per_target in metrics["variants"].items():
        for target, s in per_target.items():
            delta = (
                format_metric("delta_p_success", s.get("delta_p_success")) if "delta_p_success" in s else "-"
            )
            lines.append(
                f"| {variant} | `{target}` | {format_metric('p_success', s['p_success'])} | "
                f"{format_metric('ttc', s['ttc_mean'])} | {format_metric('ttc', s['ttc_median'])} | "
                f"{format_metric('ttc', s['ttc_p10'])} | {format_metric('ttc', s['ttc_p90'])} | {delta} |"
            )
    title = "Frequent attack paths and linked design decisions" if links else "Frequent attack paths"
    lines += ["", f"## Appendix B - {title}", ""]
    for target, entry in findings.items():
        lines.append(f"### `{target}`")
        for p in entry["paths"]:
            decisions = f" (decisions: {', '.join(p['decisions']) or 'none'})" if links else ""
            lines.append(
                f"- *{p['variant']}*, {format_metric('path_frequency', p['frequency'])}: "
                f"{' → '.join(p['path'])}{decisions}"
            )
        lines.append("")
    if not links:
        return "\n".join(lines) + "\n"
    cited = sorted(
        {d for s in report.sections for p in s.paragraphs for d in p.cited_decisions},
        key=lambda d: int(d.split("-")[1]),
    )
    if cited:
        lines += ["## Appendix C - Cited design decisions", ""]
        for decision_id in cited:
            d = lco.decision(decision_id)
            if d is not None:
                lines.append(f"- **{d.decision_id}** [{d.stage.value}] {d.summary} — {d.rationale}")
    return "\n".join(lines) + "\n"


def render_html(markdown_text: str) -> str:
    """Minimal standalone HTML rendering (headings, lists, tables as preformatted text)."""
    body = []
    for line in markdown_text.splitlines():
        escaped = html.escape(line)
        if line.startswith("### "):
            body.append(f"<h3>{escaped[4:]}</h3>")
        elif line.startswith("## "):
            body.append(f"<h2>{escaped[3:]}</h2>")
        elif line.startswith("# "):
            body.append(f"<h1>{escaped[2:]}</h1>")
        elif line.startswith("|"):
            body.append(f"<pre>{escaped}</pre>")
        elif line.startswith("- "):
            body.append(f"<li>{escaped[2:]}</li>")
        elif line:
            body.append(f"<p>{escaped}</p>")
    return (
        "<!doctype html><html><head><meta charset='utf-8'><title>Analyst report</title>"
        "<style>body{font-family:sans-serif;max-width:60rem;margin:auto;padding:1rem}"
        "pre{margin:0}</style></head><body>" + "\n".join(body) + "</body></html>\n"
    )
