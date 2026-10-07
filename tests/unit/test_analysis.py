"""WP4b: qualitative analyses on the attack graph (reachability, defenses, what-if, paths)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from mal_copilot.analysis.defenses import minimal_blocking_sets, single_defense_impact
from mal_copilot.analysis.paths import find_paths
from mal_copilot.analysis.reachability import analyse_reachability, reach
from mal_copilot.analysis.semantics import Step, StepGraph, defense_probability
from mal_copilot.analysis.whatif import AssociationCut, apply_cuts, copy_model
from mal_copilot.validators.maltoolbox_env import maltoolbox_modules
from mal_copilot.validators.toolbox_model import ToolboxModelChecker, load_language
from tests.conftest import DEMO

ENTRIES = ["alice:receivePhishing", "office-lan:access"]
TARGET = "customer-db:exfiltrate"


def graph(kinds: dict[str, str], edges: list[tuple[str, str]], **extra: Any) -> StepGraph:
    """Small hand-built graph; ``extra`` maps a name to ``enabled_probability`` or ``existence``."""
    steps = {}
    for name, kind in kinds.items():
        value = extra.get(name.replace(":", "_"))
        steps[name] = Step(
            name=name,
            kind=kind,
            asset=name.split(":")[0],
            enabled_probability=value if kind == "defense" else None,
            existence=value if kind in ("exist", "notExist") else None,
        )
    children: dict[str, list[str]] = {}
    for a, b in edges:
        children.setdefault(a, []).append(b)
    return StepGraph(steps, {k: tuple(v) for k, v in children.items()})


@pytest.fixture(scope="module")
def demo_check() -> Any:
    lg, _ = load_language((DEMO / "expected/language.mal").read_bytes(), "language.mal")
    return ToolboxModelChecker(lg).check(json.loads((DEMO / "expected/instance_model.json").read_text()))


@pytest.fixture(scope="module")
def demo(demo_check: Any) -> StepGraph:
    return StepGraph.from_attack_graph(demo_check.attack_graph)


# ---- semantics -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ttc", "p"),
    [
        (None, 0.0),
        ({"type": "function", "name": "Enabled", "arguments": []}, 1.0),
        ({"type": "function", "name": "Disabled", "arguments": []}, 0.0),
        ({"type": "function", "name": "Bernoulli", "arguments": [0.3]}, 0.3),
        ({"type": "function", "name": "Exponential", "arguments": [1.0]}, None),
    ],
)
def test_defense_probability(ttc: Any, p: float | None) -> None:
    assert defense_probability(ttc) == p


def test_or_needs_one_parent_and_needs_all() -> None:
    g = graph(
        {"a:x": "or", "a:y": "or", "a:any": "or", "a:all": "and"},
        [("a:x", "a:any"), ("a:y", "a:any"), ("a:x", "a:all"), ("a:y", "a:all")],
    )
    assert set(reach(g, ["a:x"]).depth) == {"a:x", "a:any"}
    assert set(reach(g, ["a:x", "a:y"]).depth) == {"a:x", "a:y", "a:any", "a:all"}


def test_enabled_defense_blocks_and_steps_only() -> None:
    g = graph(
        {"a:x": "or", "a:d": "defense", "a:guardedAnd": "and", "a:guardedOr": "or"},
        [("a:x", "a:guardedAnd"), ("a:d", "a:guardedAnd"), ("a:x", "a:guardedOr"), ("a:d", "a:guardedOr")],
        a_d=1.0,
    )
    result = reach(g, ["a:x"], g.enabled_defenses())
    assert set(result.depth) == {"a:x", "a:guardedOr"}
    assert result.blocked == {"a:guardedAnd": ("a:d",)}
    assert "a:guardedAnd" in reach(g, ["a:x"], g.enabled_defenses({"a:d": False})).depth


def test_uncertain_defenses_count_as_disabled() -> None:
    g = graph({"a:x": "or", "a:d": "defense", "a:y": "and"}, [("a:x", "a:y"), ("a:d", "a:y")], a_d=0.5)
    summary = analyse_reachability(g, ["a:x"], ["a:y"])
    assert summary.targets[0].reached and summary.uncertain_defenses == ["a:d"]


@pytest.mark.parametrize(
    ("kind", "existence", "reached"),
    [("exist", True, True), ("exist", False, False), ("notExist", True, False), ("notExist", False, True)],
)
def test_existence_conditions(kind: str, existence: bool, reached: bool) -> None:
    g = graph({"a:x": "or", "a:e": kind, "a:y": "and"}, [("a:x", "a:y"), ("a:e", "a:y")], a_e=existence)
    assert reach(g, ["a:x"]).reached("a:y") is reached


def test_depth_and_witness_follow_or_min_and_max() -> None:
    #  e -> a -> b -> c(AND) ;  e -> c ;  e -> d(OR) <- b
    g = graph(
        {"s:e": "or", "s:a": "or", "s:b": "or", "s:c": "and", "s:d": "or"},
        [("s:e", "s:a"), ("s:a", "s:b"), ("s:b", "s:c"), ("s:e", "s:c"), ("s:e", "s:d"), ("s:b", "s:d")],
    )
    result = reach(g, ["s:e"])
    assert result.depth["s:d"] == 1 and result.depth["s:c"] == 3
    assert result.witness("s:c") == ["s:e", "s:a", "s:b", "s:c"]
    assert result.witness("s:d") == ["s:e", "s:d"]


def test_unknown_or_non_attack_entry_points_are_rejected(demo: StepGraph) -> None:
    with pytest.raises(ValueError, match="db-server:connect"):
        reach(demo, ["db-server:conect"])
    with pytest.raises(ValueError, match="defense step"):
        reach(demo, ["db-server:patched"])


# ---- demo instance ---------------------------------------------------------------------------


def test_demo_reachability(demo: StepGraph) -> None:
    summary = analyse_reachability(demo, ENTRIES, [TARGET])
    assert (summary.attack_steps_total, summary.reached_steps, summary.plain_reachable_steps) == (19, 18, 19)
    assert summary.enabled_defenses == ["laptop-alice:patched"]
    assert summary.over_approximated == ["laptop-alice:exploitVulnerability"]
    target = summary.targets[0]
    assert target.reached and target.depth == 5
    assert target.witness == [
        "office-lan:access",
        "db-server:connect",
        "db-server:exploitVulnerability",
        "db-server:compromise",
        "customer-db:read",
        TARGET,
    ]
    blocked = analyse_reachability(demo, ENTRIES, [TARGET], {"customer-db:encrypted": True})
    assert not blocked.targets[0].reached
    assert blocked.blocked_steps["customer-db:read"] == ["customer-db:encrypted"]


def test_plain_reachability_equals_networkx(demo: StepGraph, demo_check: Any) -> None:
    import networkx as nx
    from maltoolbox.translators.networkx import attack_graph_to_nx

    nxg = attack_graph_to_nx(demo_check.attack_graph)
    ids = {nxg.nodes[i]["full_name"]: i for i in nxg.nodes}
    expected = set(ENTRIES)
    for entry in ENTRIES:
        expected |= {nxg.nodes[i]["full_name"] for i in nx.descendants(nxg, ids[entry])}
    assert demo.descendants(ENTRIES) == expected


# ---- properties ------------------------------------------------------------------------------


@st.composite
def random_graphs(draw: Any) -> tuple[StepGraph, list[str], set[str]]:
    n = draw(st.integers(3, 12))
    kinds = {f"n:s{i}": draw(st.sampled_from(["or", "and", "defense"])) for i in range(n)}
    names = sorted(kinds)
    edges = draw(
        st.lists(
            st.tuples(st.sampled_from(names), st.sampled_from(names)).filter(
                lambda e: e[0] != e[1] and kinds[e[1]] != "defense"
            ),
            max_size=3 * n,
        )
    )
    g = graph(kinds, edges)
    attack = [x for x in names if kinds[x] != "defense"]
    entries = draw(st.lists(st.sampled_from(attack), min_size=1, max_size=2)) if attack else []
    defenses = set(draw(st.lists(st.sampled_from(names), max_size=3))) & set(g.defenses())
    return g, entries, defenses


@settings(max_examples=150, deadline=None)
@given(random_graphs())
def test_reached_steps_are_within_plain_reachability(case: tuple[StepGraph, list[str], set[str]]) -> None:
    g, entries, defenses = case
    if entries:
        assert set(reach(g, entries, defenses).depth) <= g.descendants(entries)


@settings(max_examples=150, deadline=None)
@given(random_graphs())
def test_more_defenses_never_reach_more(case: tuple[StepGraph, list[str], set[str]]) -> None:
    g, entries, defenses = case
    if entries:
        assert set(reach(g, entries, defenses).depth) <= set(reach(g, entries, set()).depth)


@settings(max_examples=150, deadline=None)
@given(random_graphs())
def test_depths_satisfy_the_or_min_and_max_rules(case: tuple[StepGraph, list[str], set[str]]) -> None:
    g, entries, defenses = case
    result = reach(g, entries, defenses)
    for name, d in result.depth.items():
        if name in entries:
            assert d == 0
            continue
        reached_parents = [result.depth[p] for p in g.parents[name] if p in result.depth]
        expected = min(reached_parents) if g.steps[name].kind == "or" else max(reached_parents)
        assert d == expected + 1 and all(p in result.depth for p in result.via[name])


# ---- defenses (M3) ---------------------------------------------------------------------------


def test_single_defense_impact_on_the_demo(demo: StepGraph) -> None:
    impacts = single_defense_impact(demo, ENTRIES, [TARGET], demo.enabled_defenses())
    assert [(i.defense, i.blocked_targets, i.steps_lost) for i in impacts] == [
        ("customer-db:encrypted", [TARGET], 2),
        ("alice:securityAwarenessTraining", [], 10),
        ("cred-alice:mfa", [], 8),
        ("cred-admin:mfa", [], 3),
        ("db-server:patched", [], 1),
    ]


def test_minimal_blocking_sets_on_the_demo(demo: StepGraph) -> None:
    enabled = demo.enabled_defenses()
    sets = minimal_blocking_sets(demo, ENTRIES, [TARGET], enabled, max_size=3)
    assert sets == [
        ["customer-db:encrypted"],
        ["alice:securityAwarenessTraining", "db-server:patched"],
        ["cred-admin:mfa", "db-server:patched"],
        ["cred-alice:mfa", "db-server:patched"],
    ]
    for chosen in sets:  # every set blocks, no proper subset does
        assert not reach(demo, ENTRIES, enabled | set(chosen)).reached(TARGET)
        for drop in chosen:
            assert reach(demo, ENTRIES, enabled | (set(chosen) - {drop})).reached(TARGET)
    assert minimal_blocking_sets(demo, ENTRIES, [TARGET], enabled, max_size=1) == [["customer-db:encrypted"]]
    assert minimal_blocking_sets(demo, ENTRIES, [], enabled, max_size=2) == []


# ---- what-if (M3) ----------------------------------------------------------------------------


def _signature(attack_graph: Any) -> list[tuple[str, tuple[str, ...]]]:
    return sorted(
        (n.full_name, tuple(sorted(c.full_name for c in n.children))) for n in attack_graph.nodes.values()
    )


def test_association_cut_uses_partial_regeneration_correctly(demo_check: Any) -> None:
    cut = AssociationCut.parse("db-server.networks=office-lan")
    model, partial = apply_cuts(demo_check.model, [cut])
    full = maltoolbox_modules().AttackGraph(model.lang_graph, copy_model(model))
    assert _signature(partial) == _signature(full)
    summary = analyse_reachability(StepGraph.from_attack_graph(partial), ENTRIES, [TARGET])
    assert not summary.targets[0].reached
    original = demo_check.model.get_asset_by_name("db-server").associated_assets["networks"]
    assert {a.name for a in original} == {"office-lan"}  # the analysed model is not modified


def test_cut_given_from_both_sides_is_removed_once(demo_check: Any) -> None:
    cuts = [
        AssociationCut.parse("db-server.networks=office-lan"),
        AssociationCut.parse("office-lan.machines=db-server"),
    ]
    model, _ = apply_cuts(demo_check.model, cuts)
    assert "networks" not in model.get_asset_by_name("db-server").associated_assets


@pytest.mark.parametrize("text", ["db-server.networks", "networks=office-lan", ".x=y", "a.=b"])
def test_cut_syntax(text: str) -> None:
    with pytest.raises(ValueError, match="ASSET.FIELD=OTHER_ASSET"):
        AssociationCut.parse(text)


@pytest.mark.parametrize(
    ("text", "message"),
    [("db-server.networks=alice", "no such association"), ("mainframe.networks=office-lan", "unknown asset")],
)
def test_cut_must_exist(demo_check: Any, text: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        apply_cuts(demo_check.model, [AssociationCut.parse(text)])


# ---- paths (M3) ------------------------------------------------------------------------------


def test_paths_with_the_pattern_finder(demo: StepGraph, demo_check: Any) -> None:
    reached = reach(demo, ENTRIES, demo.enabled_defenses()).depth
    paths = find_paths(demo_check.attack_graph, "office-lan:access", TARGET, 8, 20, reached)
    assert [(p.hops, p.steps[2]) for p in paths] == [
        (5, "db-server:exploitVulnerability"),
        (5, "db-server:login"),
    ]
    assert all(p.unreachable_steps == [] for p in paths)
    assert find_paths(demo_check.attack_graph, "office-lan:access", TARGET, 4, 20) == []
    assert len(find_paths(demo_check.attack_graph, "office-lan:access", TARGET, 8, 1)) == 1


def test_paths_mark_steps_blocked_under_mal_semantics(demo: StepGraph, demo_check: Any) -> None:
    reached = reach(demo, ENTRIES, demo.enabled_defenses()).depth
    paths = find_paths(
        demo_check.attack_graph, "office-lan:access", "laptop-alice:compromise", 3, 20, reached
    )
    assert [p.unreachable_steps for p in paths] == [["laptop-alice:exploitVulnerability"], []]


def test_paths_reject_unknown_steps(demo_check: Any) -> None:
    with pytest.raises(LookupError, match="Did you mean"):
        find_paths(demo_check.attack_graph, "office-lan:acess", TARGET, 8, 20)
