"""Toolbox analysis report: validation + all qualitative analyses in one result (WP4b M4).

:func:`analyse_files` is the single entry point used by the CLI, the API and the e2e outputs:

1. load the language (``.mal``/``.mar``/``.json``/``.yml``) and validate the model file with
   :class:`~mal_copilot.validators.toolbox_model.ToolboxModelChecker`;
2. if the model is valid: graph statistics, reachability from the entry points, target findings
   with witnesses, single-defense impact, minimal blocking defense sets, qualitative results per
   scenario variant and, if requested, the effect of association cuts.

Entry points and targets are full step names ``"<asset name>:<step>"``. Without explicit entry points
the steps tagged ``@entrypoint`` in the language are used. The result contains no timestamps, so the
JSON and Markdown renderings are reproducible byte for byte (regression oracle of the demo case).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

from mal_copilot.analysis.defenses import minimal_blocking_sets, single_defense_impact
from mal_copilot.analysis.reachability import ReachabilitySummary, analyse_reachability, reach
from mal_copilot.analysis.semantics import StepGraph
from mal_copilot.analysis.whatif import AssociationCut, apply_cuts
from mal_copilot.lco.models import Diagnostic, ValidationResult
from mal_copilot.validators.maltoolbox_env import maltoolbox_modules
from mal_copilot.validators.toolbox_model import ToolboxModelCheck, ToolboxModelChecker, load_language


@dataclass
class AnalysisRequest:
    entry_points: list[str] = field(default_factory=list)  # empty -> @entrypoint tags
    targets: list[str] = field(default_factory=list)
    defense_overrides: dict[str, bool] = field(default_factory=dict)
    variants: dict[str, dict[str, bool]] = field(default_factory=dict)  # name -> defense overrides
    cuts: list[AssociationCut] = field(default_factory=list)
    max_cut_size: int = 2


class AnalysisOptions(BaseModel):
    """Serialisable analysis request (API body, CLI options). Step names: ``"<asset name>:<step>"``."""

    entry_points: list[str] = Field(default_factory=list, description="Empty: steps tagged @entrypoint.")
    targets: list[str] = Field(default_factory=list)
    defense_overrides: dict[str, bool] = Field(default_factory=dict, description="Defense -> enabled.")
    variants: dict[str, dict[str, bool]] = Field(default_factory=dict)
    cuts: list[str] = Field(default_factory=list, description="Associations to remove: ASSET.FIELD=OTHER.")

    def to_request(self, max_cut_size: int) -> AnalysisRequest:
        return AnalysisRequest(
            entry_points=list(self.entry_points),
            targets=list(self.targets),
            defense_overrides=dict(self.defense_overrides),
            variants={k: dict(v) for k, v in self.variants.items()},
            cuts=[AssociationCut.parse(c) for c in self.cuts],
            max_cut_size=max_cut_size,
        )


class GraphStats(BaseModel):
    assets: int
    nodes: int
    or_steps: int
    and_steps: int
    defenses: int
    existence_steps: int
    edges: int


class TargetFinding(BaseModel):
    target: str
    reached: bool
    depth: int | None = Field(
        description="Attack depth: steps on the shortest way if each step took one unit."
    )
    witness: list[str] = Field(description="Steps that together realise the target (an attack tree).")


class ReachabilityOut(BaseModel):
    attack_steps_total: int
    reached_steps: int
    plain_reachable_steps: int = Field(description="Plain graph reachability (ignores AND and defenses).")
    over_approximated: list[str]
    blocked_steps: dict[str, list[str]]


class DefenseImpactOut(BaseModel):
    defense: str
    blocked_targets: list[str]
    steps_lost: int


class VariantFinding(BaseModel):
    name: str
    reached_steps: int
    reached_targets: list[str]


class WhatIfOut(BaseModel):
    cuts: list[str]
    reached_steps: int
    targets: list[TargetFinding]


class ToolboxAnalysis(BaseModel):
    mal_toolbox_version: str
    language: str
    model_name: str
    stats: GraphStats
    entry_points: list[str]
    entry_point_source: Literal["request", "entrypoint-tags"]
    targets: list[str]
    enabled_defenses: list[str]
    uncertain_defenses: list[str]
    reachability: ReachabilityOut
    target_findings: list[TargetFinding]
    defense_impact: list[DefenseImpactOut]
    blocking_sets: list[list[str]]
    max_cut_size: int
    variants: list[VariantFinding] = Field(default_factory=list)
    what_if: WhatIfOut | None = None
    warnings: list[str] = Field(default_factory=list)

    def to_markdown(self) -> str:
        return render_markdown(self)


class ToolboxReport(BaseModel):
    """Validation outcome plus the analysis (``None`` if the model is invalid)."""

    passed: bool
    diagnostics: list[Diagnostic]
    analysis: ToolboxAnalysis | None = None


# ---- computation -------------------------------------------------------------------------------


def _stats(model: Any, graph: StepGraph) -> GraphStats:
    kinds = [s.kind for s in graph.steps.values()]
    return GraphStats(
        assets=len(model.assets),
        nodes=len(kinds),
        or_steps=kinds.count("or"),
        and_steps=kinds.count("and"),
        defenses=kinds.count("defense"),
        existence_steps=kinds.count("exist") + kinds.count("notExist"),
        edges=sum(len(c) for c in graph.children.values()),
    )


def _findings(
    graph: StepGraph, entries: list[str], targets: list[str], overrides: dict[str, bool]
) -> tuple[ReachabilitySummary, list[TargetFinding]]:
    summary = analyse_reachability(graph, entries, targets, overrides)
    findings = [TargetFinding(**vars(t)) for t in summary.targets]
    return summary, findings


def run_analysis(check: ToolboxModelCheck, request: AnalysisRequest) -> ToolboxAnalysis:
    """All analyses for a validated model (``check.passed`` must be true)."""
    model = check.model
    if check.attack_graph is None or model is None:
        raise ValueError("the model did not pass validation; there is no attack graph to analyse")
    graph = StepGraph.from_attack_graph(check.attack_graph)
    entries = sorted(set(request.entry_points)) or graph.entry_points()
    targets = sorted(set(request.targets))
    summary, findings = _findings(graph, entries, targets, request.defense_overrides)
    enabled = set(summary.enabled_defenses)
    warnings = []
    if not entries:
        warnings.append(
            "no entry points: none were given and the language tags no step with @entrypoint, "
            "so nothing is reachable"
        )
    if not targets:
        warnings.append("no targets given: target findings and blocking sets are empty")

    variants = []
    for name, overrides in request.variants.items():
        result = reach(graph, entries, graph.enabled_defenses({**request.defense_overrides, **overrides}))
        variants.append(
            VariantFinding(
                name=name,
                reached_steps=len(result.depth),
                reached_targets=[t for t in targets if result.reached(t)],
            )
        )

    what_if = None
    if request.cuts:
        _, cut_graph = apply_cuts(model, request.cuts)
        cut_summary, cut_findings = _findings(
            StepGraph.from_attack_graph(cut_graph), entries, targets, request.defense_overrides
        )
        what_if = WhatIfOut(
            cuts=[str(c) for c in sorted(set(request.cuts))],
            reached_steps=cut_summary.reached_steps,
            targets=cut_findings,
        )

    lg = model.lang_graph
    return ToolboxAnalysis(
        mal_toolbox_version=maltoolbox_modules().version,
        language=f"{lg.metadata.get('id', '?')} {lg.metadata.get('version', '?')}",
        model_name=model.name,
        stats=_stats(model, graph),
        entry_points=entries,
        entry_point_source="request" if request.entry_points else "entrypoint-tags",
        targets=targets,
        enabled_defenses=summary.enabled_defenses,
        uncertain_defenses=summary.uncertain_defenses,
        reachability=ReachabilityOut(
            attack_steps_total=summary.attack_steps_total,
            reached_steps=summary.reached_steps,
            plain_reachable_steps=summary.plain_reachable_steps,
            over_approximated=summary.over_approximated,
            blocked_steps=summary.blocked_steps,
        ),
        target_findings=findings,
        defense_impact=[
            DefenseImpactOut(**vars(i)) for i in single_defense_impact(graph, entries, targets, enabled)
        ],
        blocking_sets=minimal_blocking_sets(graph, entries, targets, enabled, request.max_cut_size),
        max_cut_size=request.max_cut_size,
        variants=variants,
        what_if=what_if,
        warnings=warnings,
    )


def analyse_files(
    language: bytes, language_name: str, model: bytes, request: AnalysisRequest | None = None
) -> tuple[ValidationResult | None, ToolboxReport]:
    """Validate ``model`` against ``language`` and, if valid, analyse it.

    Returns the ``ValidationResult`` of the model check (``None`` if the language could not be
    loaded) and the report. Unknown step names in the request raise ``ValueError``/``LookupError``.
    """
    lg, diagnostics = load_language(language, language_name)
    if lg is None:
        return None, ToolboxReport(passed=False, diagnostics=diagnostics)
    result, check = ToolboxModelChecker(lg).validate(model)
    report = ToolboxReport(passed=result.passed, diagnostics=result.diagnostics)
    if result.passed and request is not None:
        report.analysis = run_analysis(check, request)
    return result, report


# ---- Markdown ----------------------------------------------------------------------------------


def _list(items: Sequence[str]) -> str:
    return ", ".join(f"`{i}`" for i in items) if items else "–"


def render_markdown(a: ToolboxAnalysis) -> str:
    s, r = a.stats, a.reachability
    lines = [
        "# Attack-graph analysis (mal-toolbox)",
        "",
        f"Language `{a.language}`, model `{a.model_name}`, mal-toolbox {a.mal_toolbox_version}. "
        "Qualitative analysis: time-to-compromise is ignored; a step is reachable if the MAL rules allow it "
        "at all (OR: one parent; AND: all attack-step parents, no enabled defense, existence conditions met; "
        "entry points are assumed).",
        "",
    ]
    lines += [f"> **Warning:** {w}" for w in a.warnings] + ([""] if a.warnings else [])
    lines += [
        "## Attack graph",
        "",
        "| Assets | Nodes | OR steps | AND steps | Defenses | Existence steps | Edges |",
        "|---|---|---|---|---|---|---|",
        f"| {s.assets} | {s.nodes} | {s.or_steps} | {s.and_steps} | {s.defenses} | {s.existence_steps} "
        f"| {s.edges} |",
        "",
        f"- Entry points ({a.entry_point_source}): {_list(a.entry_points)}",
        f"- Targets: {_list(a.targets)}",
        f"- Enabled defenses: {_list(a.enabled_defenses)}",
        f"- Uncertain defenses (treated as disabled): {_list(a.uncertain_defenses)}",
        "",
        "## Reachability",
        "",
        f"{r.reached_steps} of {r.attack_steps_total} attack steps are reachable. Plain graph reachability "
        f"(ignoring AND semantics and defenses) would report {r.plain_reachable_steps}; "
        f"over-approximated: {_list(r.over_approximated)}.",
        "",
    ]
    if r.blocked_steps:
        lines += ["| Blocked AND step | Blocking conditions |", "|---|---|"]
        lines += [f"| `{k}` | {_list(v)} |" for k, v in r.blocked_steps.items()]
        lines.append("")
    if a.target_findings:
        lines += [
            "## Targets",
            "",
            "The witness lists the steps that together realise a target (an attack tree), ordered by depth.",
            "",
            "| Target | Reachable | Attack depth | Witness |",
            "|---|---|---|---|",
        ]
        for t in a.target_findings:
            depth = "–" if t.depth is None else str(t.depth)
            witness = _list(t.witness)
            lines.append(f"| `{t.target}` | {'yes' if t.reached else 'no'} | {depth} | {witness} |")
        lines.append("")
    lines += [
        "## Defenses",
        "",
        "Effect of enabling one defense alone:",
        "",
        "| Defense | Targets cut off | Attack steps no longer reachable |",
        "|---|---|---|",
    ]
    lines += [f"| `{d.defense}` | {_list(d.blocked_targets)} | {d.steps_lost} |" for d in a.defense_impact]
    lines += ["", f"Minimal defense sets that cut off every reachable target (size ≤ {a.max_cut_size}):", ""]
    lines += [f"- {_list(b)}" for b in a.blocking_sets] or ["- none up to this size"]
    lines.append("")
    if a.variants:
        lines += [
            "## Scenario variants",
            "",
            "| Variant | Reachable steps | Reachable targets |",
            "|---|---|---|",
        ]
        lines += [f"| {v.name} | {v.reached_steps} | {_list(v.reached_targets)} |" for v in a.variants]
        lines.append("")
    if a.what_if:
        w = a.what_if
        lines += [
            "## What-if: association cuts",
            "",
            f"Removed {_list(w.cuts)}: {w.reached_steps} attack steps reachable.",
            "",
            "| Target | Reachable | Attack depth |",
            "|---|---|---|",
        ]
        for t in w.targets:
            lines.append(
                f"| `{t.target}` | {'yes' if t.reached else 'no'} | {'–' if t.depth is None else t.depth} |"
            )
        lines.append("")
    return "\n".join(lines)
