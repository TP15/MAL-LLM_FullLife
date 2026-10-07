"""Which defenses cut the attacker off? (WP4b M3)

Two deterministic questions on top of :mod:`.reachability`:

* **Single-defense impact.** For every defense that is not enabled in the baseline: enable it alone
  and record which targets become unreachable and how many reached attack steps are lost.
* **Minimal blocking defense sets.** Sets of defenses which, enabled together, make *every* target
  unreachable, and of which no proper subset does. Candidates are defenses that guard a step the
  attacker reaches in the baseline (others cannot change the result). Sets are searched by size up
  to ``max_size`` (``MALC_ANALYSIS_MAX_CUT_SIZE``); larger sets are not reported, so "no set found"
  means "none up to that size".

Enabling a defense can only remove reached steps (monotonicity, checked by a property test), so a
superset of a blocking set blocks as well; that is why only minimal sets are reported.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from itertools import combinations

from mal_copilot.analysis.reachability import reach
from mal_copilot.analysis.semantics import StepGraph


@dataclass
class DefenseImpact:
    defense: str
    blocked_targets: list[str]  # reached in the baseline, unreachable with this defense enabled
    steps_lost: int


def relevant_defenses(graph: StepGraph, reached: Iterable[str], enabled: set[str]) -> list[str]:
    """Defenses not yet enabled that guard at least one reached AND step."""
    reached = set(reached)
    return [
        d
        for d in graph.defenses()
        if d not in enabled and any(k in reached and graph.steps[k].kind == "and" for k in graph.children[d])
    ]


def single_defense_impact(
    graph: StepGraph, entry_points: list[str], targets: list[str], enabled: set[str]
) -> list[DefenseImpact]:
    baseline = reach(graph, entry_points, enabled)
    reached_targets = [t for t in targets if baseline.reached(t)]
    impacts = []
    for defense in (d for d in graph.defenses() if d not in enabled):
        result = reach(graph, entry_points, enabled | {defense})
        impacts.append(
            DefenseImpact(
                defense=defense,
                blocked_targets=[t for t in reached_targets if not result.reached(t)],
                steps_lost=len(baseline.depth) - len(result.depth),
            )
        )
    # most effective first, then by name
    return sorted(impacts, key=lambda i: (-len(i.blocked_targets), -i.steps_lost, i.defense))


def minimal_blocking_sets(
    graph: StepGraph, entry_points: list[str], targets: list[str], enabled: set[str], max_size: int
) -> list[list[str]]:
    """Minimal defense sets (size <= ``max_size``) that make every reachable target unreachable."""
    baseline = reach(graph, entry_points, enabled)
    goal = [t for t in targets if baseline.reached(t)]
    if not goal:
        return []
    candidates = relevant_defenses(graph, baseline.depth, enabled)
    found: list[frozenset[str]] = []
    for size in range(1, max_size + 1):
        for combo in combinations(candidates, size):
            chosen = frozenset(combo)
            if any(smaller <= chosen for smaller in found):
                continue
            result = reach(graph, entry_points, enabled | chosen)
            if not any(result.reached(t) for t in goal):
                found.append(chosen)
    return [sorted(s) for s in found]
