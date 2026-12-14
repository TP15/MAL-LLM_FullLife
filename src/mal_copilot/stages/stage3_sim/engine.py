"""Monte Carlo attack simulation on the mal-toolbox attack graph (WP5 M4, D-010).

Model
-----
For every iteration, each attack step ``v`` of the attack graph receives a sampled
time-to-compromise ``ttc(v)`` from its distribution (language default or override). The earliest
compromise time ``T(v)`` then follows the classic MAL semantics:

* entry points:   ``T(v) = 0`` (an assumption about what the attacker holds: never blocked)
* OR step:        ``T(v) = min_{p in parents(v)} T(p) + ttc(v)``
* AND step:       ``T(v) = max_{p in necessary parents(v)} T(p) + ttc(v)``
* a step that mal-simulator considers *blocked* is never reached: ``T(v) = inf``.

Which steps are blocked and which parents are necessary is not decided here: the engine calls the rules of
mal-simulator (``node_is_blocked``, ``calculate_necessity``; D-059) on the mal-toolbox attack graph. In
short: a condition (enabled defense, unmet ``E``, met ``!E``) blocks an AND child; it blocks an OR child only
if *all* parents of that child are blocking conditions, so a defense never blocks an OR step that has an
attack-step parent. A disabled defense or a met ``E``/``!E`` requirement is not necessary for its AND child.

``T`` is computed with a Dijkstra-style label-setting algorithm (all ``ttc >= 0``). A target counts as
compromised if ``T(target) <= time_horizon``. For each reached target the *critical path* is kept:
the predecessor that determined ``T`` (for AND steps the necessary parent with the largest time).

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
from types import SimpleNamespace
from typing import Any

from mal_copilot.stages.common.language import LanguageView
from mal_copilot.stages.stage1_dsl.mal_schema import TTCDistribution
from mal_copilot.stages.stage2_instance.convert import attack_graph
from mal_copilot.stages.stage2_instance.models import InstanceSpec
from mal_copilot.stages.stage3_sim.config_schema import SimulationConfig
from mal_copilot.validators.maltoolbox_env import malsim_rules

INF = math.inf
ENGINE_VERSION = "mal-copilot-mc-1.1"  # 1.1: blocking and necessity from mal-simulator (D-059)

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
class Rules:
    """MAL traversal rules for one set of enabled defenses (from mal-simulator, D-059)."""

    blocked: frozenset[str]  # attack steps that can never be compromised
    necessary: dict[str, bool]  # node key -> necessary for its AND children


@dataclass
class Graph:
    nodes: dict[str, Node]
    model_defenses: dict[str, float]  # "inst:<asset>.<defense>" -> value in the instance model
    toolbox: Any = None  # the mal-toolbox AttackGraph the nodes were built from
    toolbox_nodes: dict[str, Any] = field(default_factory=dict)  # key -> AttackGraphNode
    _rules: dict[frozenset[str], Rules] = field(default_factory=dict, repr=False)

    @property
    def order(self) -> list[str]:
        return sorted(self.nodes)

    def rules(self, enabled: dict[str, bool]) -> Rules:
        """Blocked steps and necessity for the enabled defenses (cached per defense state)."""
        on = frozenset(k for k, v in enabled.items() if v and k in self.toolbox_nodes)
        cached = self._rules.get(on)
        if cached is not None:
            return cached
        malsim = malsim_rules()
        defenses = frozenset(self.toolbox_nodes[k] for k in on)
        by_node = {id(n): k for k, n in self.toolbox_nodes.items()}
        necessity = malsim.calculate_necessity(self.toolbox, defenses)
        state = SimpleNamespace(
            enabled_defenses=defenses, graph_state=SimpleNamespace(impossible_attack_steps=frozenset())
        )
        rules = Rules(
            blocked=frozenset(
                k
                for k, n in self.toolbox_nodes.items()
                if malsim.is_attack_step(n) and malsim.node_is_blocked(state, n)
            ),
            necessary={by_node[id(n)]: bool(v) for n, v in necessity.items()},
        )
        self._rules[on] = rules
        return rules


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
    return Graph(nodes, model_defenses, ag, {by_obj[id(n)]: n for n in ag.nodes.values()})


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
    """Earliest compromise times and critical predecessors (label-setting, Dijkstra-style).

    Blocking and necessity come from mal-simulator (:meth:`Graph.rules`); entry points are reached
    unconditionally, as in mal-simulator and the qualitative reachability (D-027).
    """
    nodes = graph.nodes
    rules = graph.rules(enabled)
    best: dict[str, float] = {}
    pred: dict[str, str] = {}
    queue: list[tuple[float, str]] = []
    for key in sorted(set(entries)):
        if key in nodes:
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
            if node.step_type not in ("or", "and") or child in done or child in rules.blocked:
                continue
            if node.step_type == "and" and not all(
                p in done for p in node.parents if rules.necessary.get(p, True)
            ):
                continue  # t is the largest parent time once the last necessary parent is settled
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


def _draw(
    graph: Graph, config: SimulationConfig, variant: str, iteration: int
) -> tuple[dict[str, float], dict[str, bool]]:
    """Sampled TTCs and defense states of one iteration of one variant."""
    rng = random.Random(config.monte_carlo.seed * 1_000_003 + iteration)
    # Draw all random numbers in a fixed order before applying the variant (CRN, D-011).
    ttc = {
        k: sample(graph.nodes[k].ttc, rng) if graph.nodes[k].step_type != "defense" else 0.0
        for k in graph.order
    }
    defense_draw = {k: rng.random() for k in graph.order if graph.nodes[k].step_type == "defense"}
    return ttc, _defense_states(graph, config, variant, defense_draw)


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
        ttc, enabled = _draw(graph, config, variant, i)
        best, pred = _propagate(graph, entries, ttc, enabled)
        times = {t: best.get(t, INF) for t in targets}
        paths = {t: _path(pred, t) for t in targets if times[t] <= mc.time_horizon}
        results.append(IterationResult(times=times, paths=paths))
    return RawResults(variant=variant, iterations=results)


def run_all(view: LanguageView, spec: InstanceSpec, config: SimulationConfig) -> dict[str, RawResults]:
    graph = build_graph(view, spec, config)
    return {v: run(view, spec, config, v, graph) for v in config.variant_names()}


def trace(
    view: LanguageView,
    spec: InstanceSpec,
    config: SimulationConfig,
    variant: str = "baseline",
    iteration: int = 0,
) -> dict[str, Any]:
    """Replay one iteration step by step, for the attacker view in the UI (D-064).

    Uses the same draws as :func:`run`, so ``combined`` reproduces that iteration exactly. Each
    attacker is additionally propagated alone from its own entry points, which shows where each
    attacker gets on its own; the engine's metrics always use all entry points together.
    Only steps reached within the time horizon are listed.
    """
    if variant not in config.variant_names():
        raise ValueError(f"unknown variant {variant!r}")
    if not 0 <= iteration < config.monte_carlo.iterations:
        raise ValueError(f"iteration must be in [0, {config.monte_carlo.iterations})")
    graph = build_graph(view, spec, config)
    ttc, enabled = _draw(graph, config, variant, iteration)
    horizon = config.monte_carlo.time_horizon

    def walk(entries: list[str]) -> dict[str, Any]:
        best, pred = _propagate(graph, entries, ttc, enabled)
        steps = sorted(
            (
                {"step": k, "time": round(t, 6), "via": pred.get(k)}
                for k, t in best.items()
                if t <= horizon and graph.nodes[k].step_type in ("or", "and")
            ),
            key=lambda s: (s["time"], s["step"]),
        )
        return {"entry_points": sorted(set(entries)), "steps": steps}

    attackers = [{"name": a.name, **walk([e.key for e in a.entry_points])} for a in config.attackers]
    return {
        "engine": ENGINE_VERSION,
        "variant": variant,
        "iteration": iteration,
        "iterations": config.monte_carlo.iterations,
        "horizon": horizon,
        "targets": [t.key for t in config.targets],
        "attackers": attackers,
        "combined": walk([e.key for e in config.entry_points()]),
    }


def reachable_ignoring_ttc(graph: Graph, entries: list[str]) -> set[str]:
    """Structural reachability (no TTCs, no defenses) - used for validator warnings."""
    zero = dict.fromkeys(graph.nodes, 0.0)
    best, _ = _propagate(graph, entries, zero, {})
    return set(best)
