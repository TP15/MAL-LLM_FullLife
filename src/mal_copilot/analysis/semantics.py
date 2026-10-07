"""Snapshot of a mal-toolbox attack graph and the MAL meaning of its nodes (WP4b M2, D-027).

mal-toolbox represents every asset × step of an instance model as an ``AttackGraphNode``. For the
analyses only a few properties matter, so they are copied into a :class:`StepGraph`:

* **attack steps** (``or``, ``and``) - what the attacker does;
* **conditions** - nodes the attacker cannot perform but which decide whether an AND step is
  possible: defenses (``defense``) and existence steps (``exist`` = ``E``, ``notExist`` = ``!E``).

A condition *holds* (lets its AND children pass) when

* a defense is **not enabled**. mal-toolbox gives a defense the TTC ``Bernoulli(p)`` with ``p`` the
  probability that it is enabled (model value or language default ``Enabled``/``Disabled``). The
  qualitative analysis counts a defense as enabled only if ``p = 1``; uncertain defenses
  (``0 < p < 1``) are treated as disabled - the worst case for the defender - and listed separately.
* an ``E`` step's requirement resolves to assets (``existence_status`` is ``True``);
* a ``!E`` step's requirement resolves to no asset (``existence_status`` is ``False``).

The snapshot is independent of mal-toolbox objects, so the semantics can be tested on small,
hand-built graphs.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

ATTACK_KINDS = frozenset({"or", "and"})
CONDITION_KINDS = frozenset({"defense", "exist", "notExist"})
ENTRYPOINT_TAG = "entrypoint"


@dataclass(frozen=True)
class Step:
    """One node of the attack graph."""

    name: str  # full name "<asset name>:<step name>"
    kind: str  # or | and | defense | exist | notExist
    asset: str
    asset_type: str = ""
    tags: tuple[str, ...] = ()
    enabled_probability: float | None = None  # defenses only
    existence: bool | None = None  # existence steps only

    @property
    def is_attack(self) -> bool:
        return self.kind in ATTACK_KINDS


def defense_probability(ttc: Mapping[str, Any] | None) -> float | None:
    """Probability that a defense is enabled, from its mal-toolbox TTC (``None`` if not a constant)."""
    if not ttc:
        return 0.0
    name = ttc.get("name")
    if name == "Enabled":
        return 1.0
    if name in ("Disabled", "Zero"):
        return 0.0
    if name == "Bernoulli" and ttc.get("arguments"):
        return float(ttc["arguments"][0])
    return None


@dataclass
class StepGraph:
    """Steps plus parent/child relations, all keyed and sorted by full name (deterministic)."""

    steps: dict[str, Step]
    children: dict[str, tuple[str, ...]]
    parents: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in self.steps:
            self.children.setdefault(name, ())
        parents: dict[str, list[str]] = {name: [] for name in self.steps}
        for name, kids in self.children.items():
            for kid in kids:
                parents[kid].append(name)
        self.parents = {name: tuple(sorted(ps)) for name, ps in parents.items()}
        self.children = {name: tuple(sorted(kids)) for name, kids in self.children.items()}

    @classmethod
    def from_attack_graph(cls, graph: Any) -> StepGraph:
        steps, children = {}, {}
        for node in graph.nodes.values():
            asset = node.model_asset
            steps[node.full_name] = Step(
                name=node.full_name,
                kind=node.type,
                asset=asset.name if asset is not None else "",
                asset_type=asset.type if asset is not None else "",
                tags=tuple(sorted(node.tags or ())),
                enabled_probability=defense_probability(node.ttc) if node.type == "defense" else None,
                existence=node.existence_status,
            )
            children[node.full_name] = tuple(c.full_name for c in node.children)
        return cls(steps, children)

    # ---- queries -------------------------------------------------------------------------------

    def attack_steps(self) -> list[str]:
        return sorted(n for n, s in self.steps.items() if s.is_attack)

    def defenses(self) -> list[str]:
        return sorted(n for n, s in self.steps.items() if s.kind == "defense")

    def entry_points(self) -> list[str]:
        """Attack steps tagged ``@entrypoint`` in the language."""
        return sorted(n for n, s in self.steps.items() if s.is_attack and ENTRYPOINT_TAG in s.tags)

    def enabled_defenses(self, overrides: Mapping[str, bool] | None = None) -> set[str]:
        """Defenses that are certainly enabled (``p = 1``), after applying ``overrides``."""
        enabled = {n for n in self.defenses() if self.steps[n].enabled_probability == 1.0}
        for name, on in (overrides or {}).items():
            self.require(name, kinds={"defense"})
            (enabled.add if on else enabled.discard)(name)
        return enabled

    def uncertain_defenses(self) -> list[str]:
        return [n for n in self.defenses() if self.steps[n].enabled_probability not in (0.0, 1.0)]

    def condition_holds(self, name: str, enabled_defenses: set[str]) -> bool:
        step = self.steps[name]
        if step.kind == "defense":
            return name not in enabled_defenses
        if step.kind == "exist":
            return bool(step.existence)
        if step.kind == "notExist":
            return not step.existence
        return True

    def require(self, name: str, kinds: Iterable[str] = ATTACK_KINDS) -> Step:
        """Return a step or raise ``ValueError`` with close matches (for user-given names)."""
        step = self.steps.get(name)
        kinds = set(kinds)
        if step is None or step.kind not in kinds:
            asset = name.split(":", 1)[0]
            near = sorted(n for n, s in self.steps.items() if s.asset == asset and s.kind in kinds)
            what = "unknown step" if step is None else f"'{name}' is a {step.kind} step"
            raise ValueError(f"{what} '{name}'; expected one of {sorted(kinds)} steps, e.g. {near[:8]}")
        return step

    def descendants(self, sources: Iterable[str]) -> set[str]:
        """Plain graph reachability along child edges (what ``networkx.descendants`` returns)."""
        seen = set(sources)
        queue = deque(sorted(seen))
        while queue:
            for kid in self.children[queue.popleft()]:
                if kid not in seen:
                    seen.add(kid)
                    queue.append(kid)
        return seen
