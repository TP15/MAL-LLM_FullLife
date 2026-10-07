"""Path enumeration with the mal-toolbox pattern finder (WP4b M3).

``find_paths`` lists node sequences from a source step to a target step along child edges, using
``SearchPattern([source, ANY x (0 .. hops-1), target])``. These are *graph* paths: they ignore AND
semantics and defenses, so a path is a way an attack can *propagate*, not necessarily one that works
on its own. Each path is therefore annotated with the steps on it that are not reachable under MAL
semantics (from :mod:`.reachability`), e.g. an AND step whose other parents are missing or which an
enabled defense blocks.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from mal_copilot.validators.maltoolbox_env import maltoolbox_modules


@dataclass
class AttackPath:
    steps: list[str]
    unreachable_steps: list[str]  # steps on the path not reached under MAL semantics

    @property
    def hops(self) -> int:
        return len(self.steps) - 1


def find_paths(
    attack_graph: Any,
    source: str,
    target: str,
    max_hops: int,
    max_paths: int,
    reached: Collection[str] | None = None,
) -> list[AttackPath]:
    """Shortest ``max_paths`` paths (ties by name) with at most ``max_hops`` edges."""
    maltoolbox_modules()  # configure mal-toolbox before importing any of its modules
    from maltoolbox.patternfinder.attackgraph_patterns import SearchCondition, SearchPattern

    for name in (source, target):
        attack_graph.get_node_by_full_name(name)  # LookupError with a suggestion if misspelt
    if max_hops < 1:
        return []
    pattern = SearchPattern(
        [
            SearchCondition(lambda n: n.full_name == source),
            SearchCondition(SearchCondition.ANY, min_repeated=0, max_repeated=max_hops - 1),
            SearchCondition(lambda n: n.full_name == target),
        ]
    )
    found = sorted({tuple(n.full_name for n in match) for match in pattern.find_matches(attack_graph)})
    found.sort(key=len)  # stable: shortest first, then by name
    return [
        AttackPath(list(p), [] if reached is None else [s for s in p if s not in reached])
        for p in found[:max_paths]
    ]
