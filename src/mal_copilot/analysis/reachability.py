"""Qualitative reachability with MAL semantics (WP4b M2, D-027).

Given entry points and the set of enabled defenses, the *reached* steps are the least fixpoint of

* every entry point is reached (depth 0), unconditionally: an entry point is an assumption about
  what the attacker already holds, so conditions guarding it are not applied;
* an **OR** step is reached if at least one of its attack-step parents is reached;
* an **AND** step is reached if *all* its attack-step parents are reached (at least one) **and**
  every condition parent holds (no enabled defense, existence requirement met);
* an AND step without attack-step parents is reachable only as an entry point;
* conditions never block an OR step. This is MAL semantics: an enabled defense only blocks AND
  steps, and the stage-1 lint ``MAL_DEFENSE_GUARDS_OR_STEP`` warns about defenses on OR steps.

Time-to-compromise distributions are ignored: the question is "possible at all?", not "how fast?"
(the Monte Carlo engine of WP5 answers the latter). The **attack depth** of a reached step counts
attack steps along the cheapest way to it if every step took one unit of time:
``depth(OR) = min(parent depths) + 1``, ``depth(AND) = max(parent depths) + 1``. It is computed with
the same label-setting idea as the simulation engine (unit weights), so results are deterministic;
ties are broken by full name.

For every reached step, ``via`` records the parents that determined its depth (one parent for OR,
all attack-step parents for AND). Following ``via`` back from a target gives a **witness**: a set of
steps that together realise the target - for AND steps it branches, so it is an attack *tree*.

**Plain reachability** (descendants along child edges, as ``networkx`` on ``attack_graph_to_nx``)
ignores AND semantics and defenses; it is an over-approximation. :func:`analyse_reachability`
reports both, so the difference can be quantified.
"""

from __future__ import annotations

import heapq
from collections.abc import Iterable
from dataclasses import dataclass, field

from mal_copilot.analysis.semantics import StepGraph


@dataclass
class Reachability:
    entry_points: list[str]
    enabled_defenses: set[str]
    depth: dict[str, int]  # reached attack step -> attack depth
    via: dict[str, tuple[str, ...]]
    blocked: dict[str, tuple[str, ...]] = field(default_factory=dict)  # AND step -> conditions that block it

    def reached(self, name: str) -> bool:
        return name in self.depth

    def witness(self, target: str) -> list[str]:
        """Steps that realise ``target``, ordered by depth then name (empty if unreachable)."""
        if target not in self.depth:
            return []
        seen, stack = {target}, [target]
        while stack:
            for parent in self.via.get(stack.pop(), ()):
                if parent not in seen:
                    seen.add(parent)
                    stack.append(parent)
        return sorted(seen, key=lambda n: (self.depth[n], n))


def reach(
    graph: StepGraph, entry_points: Iterable[str], enabled_defenses: Iterable[str] = ()
) -> Reachability:
    """Least fixpoint of the MAL reachability rules (see module docstring)."""
    entries = sorted(set(entry_points))
    for name in entries:
        graph.require(name)
    enabled = set(enabled_defenses)

    attack_parents = {
        name: [p for p in graph.parents[name] if graph.steps[p].is_attack] for name in graph.attack_steps()
    }
    missing = {name: len(ps) for name, ps in attack_parents.items()}
    depth: dict[str, int] = {}
    via: dict[str, tuple[str, ...]] = {}
    blocked: dict[str, tuple[str, ...]] = {}
    heap: list[tuple[int, str, tuple[str, ...]]] = [(0, name, ()) for name in entries]
    heapq.heapify(heap)

    while heap:
        d, name, parents = heapq.heappop(heap)
        if name in depth:
            continue
        depth[name], via[name] = d, parents
        for kid in graph.children[name]:
            step = graph.steps[kid]
            if kid in depth or not step.is_attack:
                continue
            if step.kind == "or":
                heapq.heappush(heap, (d + 1, kid, (name,)))
                continue
            missing[kid] -= 1  # AND: parents are popped in order of depth, the last one is the deepest
            if missing[kid] == 0:
                failing = tuple(
                    p
                    for p in graph.parents[kid]
                    if not graph.steps[p].is_attack and not graph.condition_holds(p, enabled)
                )
                if failing:
                    blocked[kid] = failing
                else:
                    heapq.heappush(heap, (d + 1, kid, tuple(attack_parents[kid])))
    return Reachability(entries, enabled, depth, via, blocked)


@dataclass
class TargetResult:
    target: str
    reached: bool
    depth: int | None
    witness: list[str]


@dataclass
class ReachabilitySummary:
    entry_points: list[str]
    enabled_defenses: list[str]
    uncertain_defenses: list[str]
    attack_steps_total: int
    reached_steps: int
    plain_reachable_steps: int  # over-approximation (plain graph reachability)
    over_approximated: list[str]  # reachable in the plain graph, not under MAL semantics
    blocked_steps: dict[str, list[str]]
    targets: list[TargetResult]
    result: Reachability = field(repr=False)


def analyse_reachability(
    graph: StepGraph,
    entry_points: Iterable[str],
    targets: Iterable[str] = (),
    defense_overrides: dict[str, bool] | None = None,
) -> ReachabilitySummary:
    entries = sorted(set(entry_points))
    enabled = graph.enabled_defenses(defense_overrides)
    result = reach(graph, entries, enabled)
    plain = {n for n in graph.descendants(entries) if graph.steps[n].is_attack}
    target_results = []
    for target in sorted(set(targets)):
        graph.require(target)
        target_results.append(
            TargetResult(target, result.reached(target), result.depth.get(target), result.witness(target))
        )
    return ReachabilitySummary(
        entry_points=entries,
        enabled_defenses=sorted(enabled),
        uncertain_defenses=graph.uncertain_defenses(),
        attack_steps_total=len(graph.attack_steps()),
        reached_steps=len(result.depth),
        plain_reachable_steps=len(plain),
        over_approximated=sorted(plain - result.depth.keys()),
        blocked_steps={k: list(v) for k, v in sorted(result.blocked.items())},
        targets=target_results,
        result=result,
    )
