"""Monte Carlo attack simulation on the mal-toolbox attack graph (WP5 M4, D-010).

Model
-----
For every iteration, each attack step ``v`` of the attack graph receives a sampled
time-to-compromise ``ttc(v)`` from its distribution (language default or override). The earliest
compromise time ``T(v)`` then follows the classic MAL semantics:

* entry points:   ``T(v) = 0``
* OR step:        ``T(v) = min_{p in parents(v)} T(p) + ttc(v)``
* AND step:       ``T(v) = max_{p in parents(v)} T(p) + ttc(v)``  (all attack-step parents needed)
* any step with an *enabled* defense among its parents is blocked: ``T(v) = inf``.

``T`` is computed with a Dijkstra-style label-setting algorithm (all ``ttc >= 0``). A target counts as
compromised if ``T(target) <= time_horizon``. For each reached target the *critical path* is kept:
the predecessor that determined ``T`` (for AND steps the parent with the largest time).

Distributions: ``Exponential(rate)``, ``Gamma(shape, scale)``, ``LogNormal(mu, sigma)``,
``Uniform(a, b)``, ``Pareto(min, shape)``, ``TruncatedNormal(mean, sd)`` (resampled until >= 0),
``Binomial(n, p)``, ``Bernoulli(p)`` (0 with probability p, otherwise infinite - "the step works
or it does not"; in a product ``Bernoulli(p) * X`` the step takes ``X`` with probability p),
``Zero``/``Enabled`` (0), ``Infinity``/``Disabled`` (inf) and the named MAL
shortcuts ``EasyAndCertain = Exponential(1)``, ``EasyAndUncertain = Bernoulli(0.5)*Exponential(1)``,
``HardAndCertain = Exponential(0.1)``, ``HardAndUncertain = Bernoulli(0.5)*Exponential(0.1)``,
``VeryHardAndCertain = Exponential(0.01)``, ``VeryHardAndUncertain = Bernoulli(0.5)*Exponential(0.01)``.
Arithmetic combinations of distributions (``+ - * / ^``) are evaluated on the samples.

Defense states: configuration > instance model (1.0/0.0) > language default
(``Enabled``/``Disabled``/``Bernoulli(p)``, sampled per iteration).

Reproducibility and common random numbers (D-011)
-------------------------------------------------
Iteration ``i`` uses ``random.Random(seed * 1_000_003 + i)`` and draws the samples of all steps and
defenses in a fixed (sorted) order *before* the variant is applied. Every variant therefore sees
exactly the same random numbers; differences between variants are caused by the variant only.
"""

from __future__ import annotations

import heapq
import math
import random
from dataclasses import dataclass, field
from typing import Any

from mal_copilot.stages.common.language import LanguageView
from mal_copilot.stages.stage1_dsl.mal_schema import TTCDistribution
from mal_copilot.stages.stage2_instance.convert import attack_graph
from mal_copilot.stages.stage2_instance.models import InstanceSpec
from mal_copilot.stages.stage3_sim.config_schema import SimulationConfig

INF = math.inf
ENGINE_VERSION = "mal-copilot-mc-1.0"

_NAMED: dict[str, dict[str, Any]] = {
    "EasyAndCertain": {"type": "function", "name": "Exponential", "arguments": [1.0]},
    "HardAndCertain": {"type": "function", "name": "Exponential", "arguments": [0.1]},
    "VeryHardAndCertain": {"type": "function", "name": "Exponential", "arguments": [0.01]},
}
for _name, _rate in (("EasyAndUncertain", 1.0), ("HardAndUncertain", 0.1), ("VeryHardAndUncertain", 0.01)):
    _NAMED[_name] = {
        "type": "multiplication",
        "lhs": {"type": "function", "name": "Bernoulli", "arguments": [0.5]},
        "rhs": {"type": "function", "name": "Exponential", "arguments": [_rate]},
    }


def ttc_expression(dist: TTCDistribution) -> dict[str, Any]:
    """Stage-1 ``TTCDistribution`` -> mal-toolbox TTC expression dict."""
    return {"type": "function", "name": dist.distribution, "arguments": list(dist.parameters)}


def sample(expr: dict[str, Any] | None, rng: random.Random) -> float:
    """Draw one sample of a mal-toolbox TTC expression (``None`` = instantaneous)."""
    if expr is None:
        return 0.0
    kind = expr.get("type")
    if kind == "number":
        return float(expr["value"])
    if kind == "multiplication":
        # Bernoulli(p) * X: with probability p the step is feasible and takes X, otherwise never.
        for gate, other in ((expr["lhs"], expr["rhs"]), (expr["rhs"], expr["lhs"])):
            if gate.get("name") == "Bernoulli":
                feasible = rng.random() < float(gate["arguments"][0])
                return sample(other, rng) if feasible else INF
    if kind in ("addition", "subtraction", "multiplication", "division", "exponentiation"):
        a, b = sample(expr["lhs"], rng), sample(expr["rhs"], rng)
        if kind == "addition":
            return a + b
        if kind == "subtraction":
            return max(0.0, a - b)
        if kind == "multiplication":
            return INF if INF in (a, b) else a * b
        if kind == "division":
            return INF if b == 0 else a / b
        return a**b
    name, args = expr.get("name"), [float(x) for x in expr.get("arguments", [])]
    if name in _NAMED:
        return sample(_NAMED[name], rng)
    if name in ("Zero", "Enabled"):
        return 0.0
    if name in ("Infinity", "Disabled"):
        return INF
    if name == "Exponential":
        return rng.expovariate(args[0])
    if name == "Bernoulli":
        return 0.0 if rng.random() < args[0] else INF
    if name == "Gamma":
        return rng.gammavariate(args[0], args[1])
    if name == "LogNormal":
        return rng.lognormvariate(args[0], args[1])
    if name == "Uniform":
        return rng.uniform(args[0], args[1])
    if name == "Pareto":
        return args[0] * rng.paretovariate(args[1])
    if name == "TruncatedNormal":
        for _ in range(1000):
            value = rng.gauss(args[0], args[1])
            if value >= 0:
                return value
        return 0.0
    if name == "Binomial":
        return float(sum(rng.random() < args[1] for _ in range(int(args[0]))))
    raise ValueError(f"unsupported distribution {name}")


def defense_probability(expr: dict[str, Any] | None) -> float:
    """Probability that a defense is enabled by default according to the language."""
    if expr is None:
        return 0.0
    name = expr.get("name")
    if name == "Enabled":
        return 1.0
    if name == "Bernoulli":
        return float(expr["arguments"][0])
    return 0.0  # Disabled, Zero, unknown


@dataclass
class Node:
    key: str  # inst:<asset>.<step>
    asset_id: str
    step: str
    step_type: str  # or | and | defense | exist | notExist
    ttc: dict[str, Any] | None
    children: list[str] = field(default_factory=list)
    parents: list[str] = field(default_factory=list)


@dataclass
class Graph:
    nodes: dict[str, Node]
    model_defenses: dict[str, float]  # "inst:<asset>.<defense>" -> value in the instance model

    @property
    def order(self) -> list[str]:
        return sorted(self.nodes)


def build_graph(view: LanguageView, spec: InstanceSpec, config: SimulationConfig) -> Graph:
    ag = attack_graph(spec, view)
    types = {a.id: a.type for a in spec.assets}
    nodes: dict[str, Node] = {}
    by_obj: dict[int, str] = {}
    for node in ag.nodes.values():
        asset_id = node.model_asset.name
        key = f"inst:{asset_id}.{node.name}"
        nodes[key] = Node(key, asset_id, node.name, node.type, node.ttc)
        by_obj[id(node)] = key
    for node in ag.nodes.values():
        key = by_obj[id(node)]
        nodes[key].children = sorted(by_obj[id(c)] for c in node.children)
        nodes[key].parents = sorted(by_obj[id(p)] for p in node.parents)
    for override in config.ttc_overrides:  # instance-specific overrides win over type overrides
        for n in nodes.values():
            same_step = n.step == override.attack_step
            if (
                same_step
                and override.asset_id is None
                and override.asset_type
                and view.is_subtype(types[n.asset_id], override.asset_type)
            ):
                n.ttc = ttc_expression(override.distribution)
    for override in config.ttc_overrides:
        if override.asset_id is not None:
            key = f"inst:{override.asset_id}.{override.attack_step}"
            if key in nodes:
                nodes[key].ttc = ttc_expression(override.distribution)
    model_defenses = {
        f"inst:{a.id}.{d.name}": (1.0 if d.enabled else 0.0) for a in spec.assets for d in a.defenses
    }
    return Graph(nodes, model_defenses)


@dataclass
class IterationResult:
    times: dict[str, float]  # target key -> earliest compromise time (inf = not reached)
    paths: dict[str, list[str]]  # target key -> critical path (entry ... target), reached targets only


@dataclass
class RawResults:
    variant: str
    iterations: list[IterationResult]


def _defense_states(
    graph: Graph, config: SimulationConfig, variant: str, rng_draw: dict[str, float]
) -> dict[str, bool]:
    states: dict[str, bool] = {}
    for key, node in graph.nodes.items():
        if node.step_type != "defense":
            continue
        if key in graph.model_defenses:
            states[key] = graph.model_defenses[key] >= 0.5
        else:
            states[key] = rng_draw[key] < defense_probability(node.ttc)
    for d in config.defense_states:
        states[f"inst:{d.asset_id}.{d.defense}"] = d.enabled
    if variant != "baseline":
        chosen = next(v for v in config.variants if v.name == variant)
        for d in chosen.defense_states:
            states[f"inst:{d.asset_id}.{d.defense}"] = d.enabled
    return states


def _propagate(
    graph: Graph, entries: list[str], ttc: dict[str, float], enabled: dict[str, bool]
) -> tuple[dict[str, float], dict[str, str]]:
    """Earliest compromise times and critical predecessors (label-setting, Dijkstra-style)."""
    nodes = graph.nodes
    best: dict[str, float] = {}
    pred: dict[str, str] = {}
    and_reached: dict[str, int] = {}
    queue: list[tuple[float, str]] = []

    def blocked(key: str) -> bool:
        return any(nodes[p].step_type == "defense" and enabled.get(p, False) for p in nodes[key].parents)

    for key in sorted(set(entries)):
        if key in nodes and not blocked(key):
            best[key] = 0.0
            heapq.heappush(queue, (0.0, key))
    done: set[str] = set()
    while queue:
        t, key = heapq.heappop(queue)
        if key in done or t > best.get(key, INF):
            continue
        done.add(key)
        for child in nodes[key].children:
            node = nodes[child]
            if node.step_type == "defense" or child in done or blocked(child):
                continue
            if node.step_type == "and":
                and_reached[child] = and_reached.get(child, 0) + 1
                needed = sum(1 for p in node.parents if nodes[p].step_type not in ("defense",))
                if and_reached[child] < needed:
                    continue
            candidate = t + ttc[child]
            if candidate < best.get(child, INF):
                best[child] = candidate
                pred[child] = key
                heapq.heappush(queue, (candidate, child))
    return best, pred


def _path(pred: dict[str, str], target: str) -> list[str]:
    path = [target]
    while path[-1] in pred and len(path) < 10_000:
        path.append(pred[path[-1]])
    return list(reversed(path))


def run(
    view: LanguageView,
    spec: InstanceSpec,
    config: SimulationConfig,
    variant: str = "baseline",
    graph: Graph | None = None,
) -> RawResults:
    """Run ``config.monte_carlo.iterations`` iterations of ``variant``."""
    graph = graph or build_graph(view, spec, config)
    entries = [e.key for e in config.entry_points()]
    targets = [t.key for t in config.targets]
    mc = config.monte_carlo
    results = []
    for i in range(mc.iterations):
        rng = random.Random(mc.seed * 1_000_003 + i)
        # Draw all random numbers in a fixed order before applying the variant (CRN, D-011).
        ttc = {
            k: sample(graph.nodes[k].ttc, rng) if graph.nodes[k].step_type != "defense" else 0.0
            for k in graph.order
        }
        defense_draw = {k: rng.random() for k in graph.order if graph.nodes[k].step_type == "defense"}
        enabled = _defense_states(graph, config, variant, defense_draw)
        best, pred = _propagate(graph, entries, ttc, enabled)
        times = {t: best.get(t, INF) for t in targets}
        paths = {t: _path(pred, t) for t in targets if times[t] <= mc.time_horizon}
        results.append(IterationResult(times=times, paths=paths))
    return RawResults(variant=variant, iterations=results)


def run_all(view: LanguageView, spec: InstanceSpec, config: SimulationConfig) -> dict[str, RawResults]:
    graph = build_graph(view, spec, config)
    return {v: run(view, spec, config, v, graph) for v in config.variant_names()}


def reachable_ignoring_ttc(graph: Graph, entries: list[str]) -> set[str]:
    """Structural reachability (no TTCs, no defenses) - used for validator warnings."""
    zero = dict.fromkeys(graph.nodes, 0.0)
    best, _ = _propagate(graph, entries, zero, {})
    return set(best)
