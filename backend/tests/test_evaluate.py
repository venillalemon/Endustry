import random

import pytest
from fastapi.testclient import TestClient

from ark_solver import GraphError, evaluate
from ark_solver.api import app
from ark_solver.rules import level


class G:
    """Tiny graph builder for tests.

    `edge(..., beta=b, alpha=a)` adds a port named after the edge to the core at that end,
    so a test reads as "this edge takes b per run from its source and feeds a per run".
    """

    def __init__(self):
        self.nodes, self.edges = [], []

    def core(self, id, rate):
        self.nodes.append({"id": id, "kind": "core", "rate": rate, "inputs": {}, "outputs": {}})

    def split(self, id):
        self.nodes.append({"id": id, "kind": "split"})

    def merge(self, id):
        self.nodes.append({"id": id, "kind": "merge"})

    def edge(self, id, source, target, cap=30, alpha=None, beta=None):
        e = {"id": id, "source": source, "target": target, "cap": cap}
        by_id = {n["id"]: n for n in self.nodes}
        if beta is not None:
            by_id[source]["outputs"][id] = beta
            e["source_port"] = id
        if alpha is not None:
            by_id[target]["inputs"][id] = alpha
            e["target_port"] = id
        self.edges.append(e)

    def dict(self):
        return {"nodes": self.nodes, "edges": self.edges}


METHODS = ["auto", "iterate", "milp"]


def flows(g, method="auto"):
    res = evaluate(g.dict(), {"method": method})
    assert res.residual < 1e-6
    return {k: v.flow for k, v in res.edges.items()}, res


def approx(d):
    return pytest.approx(d, abs=1e-5)


# ------------------------------------------------------------------ level


def test_level():
    assert level(30, [30, 30]) == pytest.approx(10)
    assert level(30, [5, 30]) == pytest.approx(12.5)
    assert level(30, [5, 8]) == pytest.approx(17)
    assert level(12, []) == pytest.approx(12)
    assert level(0, [5, 8]) == 0


# ------------------------------------------------------------------ chains


@pytest.mark.parametrize("method", METHODS)
def test_blocking_travels_upstream(method):
    g = G()
    g.core("src", 30), g.core("m", 30), g.core("sink", 10)
    g.edge("e1", "src", "m", beta=1, alpha=1)
    g.edge("e2", "m", "sink", beta=1, alpha=1)
    f, res = flows(g, method)
    assert f == approx({"e1": 10, "e2": 10})
    assert res.edges["e1"].offer == pytest.approx(30)
    assert res.edges["e1"].accept == pytest.approx(10)
    assert res.nodes["src"].blocked_by == ["e1"] and res.nodes["m"].blocked_by == ["e2"]
    assert res.nodes["m"].utilization == pytest.approx(1 / 3)
    assert res.nodes["sink"].utilization == pytest.approx(1)


@pytest.mark.parametrize("method", METHODS)
def test_starving_travels_downstream(method):
    g = G()
    g.core("src", 10), g.core("m", 30), g.core("sink", 30)
    g.edge("e1", "src", "m", beta=1, alpha=1)
    g.edge("e2", "m", "sink", beta=1, alpha=1)
    f, res = flows(g, method)
    assert f == approx({"e1": 10, "e2": 10})
    assert res.nodes["m"].starved_by == ["e1"] and res.nodes["sink"].starved_by == ["e2"]


@pytest.mark.parametrize("method", METHODS)
def test_edge_cap_limits(method):
    g = G()
    g.core("src", 60), g.core("sink", 60)
    g.edge("e", "src", "sink", cap=30, beta=1, alpha=1)
    assert flows(g, method)[0] == approx({"e": 30})


@pytest.mark.parametrize("method", METHODS)
def test_recipe_ratio(method):
    # 2 A + 1 B -> 1 C, B is short
    g = G()
    g.core("a", 30), g.core("b", 6), g.core("m", 30), g.core("sink", 30)
    g.edge("a", "a", "m", beta=1, alpha=2)
    g.edge("b", "b", "m", beta=1, alpha=1)
    g.edge("c", "m", "sink", beta=1, alpha=1)
    f, res = flows(g, method)
    assert f == approx({"a": 12, "b": 6, "c": 6})
    assert res.nodes["m"].starved_by == ["b"]


# ------------------------------------------------------------------ split / merge


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize(
    "supply, takes, expected, sent",
    [
        (30, [30, 30, 30], [10, 10, 10], 30),
        (30, [5, 30, 30], [5, 12.5, 12.5], 30),  # a slow branch backs up, the rest share
        (12, [5, 30, 30], [4, 4, 4], 12),  # nothing backs up: plain round-robin
        (30, [5, 8, 30], [5, 8, 17], 30),
        (30, [5, 8, 10], [5, 8, 10], 23),  # everything backs up: the supply is blocked
        (30, [30, 30], [15, 15], 30),  # an unconnected port does not exist
    ],
)
def test_splitter(method, supply, takes, expected, sent):
    g = G()
    g.core("src", supply), g.split("s")
    g.edge("in", "src", "s", beta=1)
    for k, t in enumerate(takes):
        g.core(f"k{k}", t)
        g.edge(f"out{k}", "s", f"k{k}", alpha=1)
    f, _ = flows(g, method)
    assert [f[f"out{k}"] for k in range(len(takes))] == approx(expected)
    assert f["in"] == pytest.approx(sent)


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize(
    "offers, demand, expected",
    [
        ([30, 30, 30], 30, [10, 10, 10]),
        ([5, 30, 30], 30, [5, 12.5, 12.5]),  # an input that runs dry gives up its turn
        ([5, 8, 10], 30, [5, 8, 10]),
        ([20, 20], 60, [15, 15]),  # the out-belt is the limit
    ],
)
def test_converger(method, offers, demand, expected):
    g = G()
    g.merge("m"), g.core("sink", demand)
    g.edge("out", "m", "sink", alpha=1)
    for k, s in enumerate(offers):
        g.core(f"k{k}", s)
        g.edge(f"in{k}", f"k{k}", "m", beta=1)
    f, _ = flows(g, method)
    assert [f[f"in{k}"] for k in range(len(offers))] == approx(expected)


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("need, each", [(60, 15), (10, 5)])
def test_parallel_belts_into_one_machine(method, need, each):
    # splitter -> two belts -> the same machine (internal merge, unlimited internal edge)
    g = G()
    g.core("src", 30), g.split("s"), g.merge("mg"), g.core("mach", need)
    g.edge("in", "src", "s", beta=1)
    g.edge("b1", "s", "mg"), g.edge("b2", "s", "mg")
    g.edge("internal", "mg", "mach", cap=None, alpha=1)
    f, _ = flows(g, method)
    assert f == approx({"in": 2 * each, "b1": each, "b2": each, "internal": 2 * each})


# ------------------------------------------------------------------ split then merge


def reconverge(parts_per_run, bottles_per_run):
    """30 nuggets -> splitter -> [fitting 1:1, shaping 2:1] -> packer needing both."""
    g = G()
    g.core("src", 30), g.split("s"), g.core("fit", 30), g.core("shape", 30), g.core("pack", 6), g.core("sink", 30)
    g.edge("nug", "src", "s", beta=1)
    g.edge("to_fit", "s", "fit", alpha=1)
    g.edge("to_shape", "s", "shape", alpha=2)
    g.edge("parts", "fit", "pack", beta=1, alpha=parts_per_run)
    g.edge("bottles", "shape", "pack", beta=1, alpha=bottles_per_run)
    g.edge("out", "pack", "sink", beta=1, alpha=1)
    return g


@pytest.mark.parametrize("method", METHODS)
def test_reconverging_branches_balance_through_the_splitter(method):
    # The packer wants 10 parts : 2 bottles, so the bottle branch backs up and the
    # splitter hands its share to the parts branch: 10x + 2*2x = 30  ->  x = 15/7.
    f, res = flows(reconverge(10, 2), method)
    x = 15 / 7
    assert f == approx({"nug": 30, "to_fit": 10 * x, "to_shape": 4 * x, "parts": 10 * x, "bottles": 2 * x, "out": x})
    if method != "iterate":
        assert res.unique is True


@pytest.mark.parametrize("method", METHODS)
def test_reconverging_branches_starved_side(method):
    # 10 parts : 5 bottles happens to match an even split exactly.
    f, _ = flows(reconverge(10, 5), method)
    assert f == approx({"nug": 30, "to_fit": 15, "to_shape": 15, "parts": 15, "bottles": 7.5, "out": 1.5})


def test_same_machines_different_wiring_different_output():
    def line(tree):
        g = G()
        g.core("src", 30), g.core("fit", 30), g.core("shape", 30), g.core("d1", 30), g.core("d2", 30)
        g.split("s")
        g.edge("in", "src", "s", beta=1)
        g.edge("parts", "fit", "d1", beta=1, alpha=1)
        g.edge("bottles", "shape", "d2", beta=1, alpha=1)
        if tree == "two-way":
            g.edge("a", "s", "fit", alpha=1)
            g.edge("b", "s", "shape", alpha=2)
        else:  # three-way, two of the belts go to the shaper
            g.merge("mg")
            g.edge("a", "s", "fit", alpha=1)
            g.edge("b1", "s", "mg"), g.edge("b2", "s", "mg")
            g.edge("b", "mg", "shape", cap=None, alpha=2)
        return flows(g)[0]

    two, three = line("two-way"), line("three-way")
    assert (two["parts"], two["bottles"]) == approx((15, 7.5))
    assert (three["parts"], three["bottles"]) == approx((10, 10))


# ------------------------------------------------------------------ several steady states


def seed_loop():
    # planter: 1 seed + 1 water -> 2 grass; collector: 1 grass -> 1 seed; spare grass leaves
    g = G()
    g.core("pump", 60), g.core("plant", 30), g.split("ps"), g.core("col", 30), g.core("sink", 30)
    g.edge("water", "pump", "plant", cap=120, beta=1, alpha=1)
    g.edge("grass", "plant", "ps", cap=None, beta=2)
    g.edge("g_col", "ps", "col", alpha=1)
    g.edge("g_out", "ps", "sink", alpha=1)
    g.edge("seed", "col", "plant", beta=1, alpha=1)
    return g


@pytest.mark.parametrize("method", ["auto", "milp"])
def test_loop_that_needs_priming(method):
    f, res = flows(seed_loop(), method)
    assert f == approx({"water": 30, "grass": 60, "g_col": 30, "g_out": 30, "seed": 30})
    assert res.unique is False
    assert {e.flow for e in res.lower.edges.values()} == {0.0}
    assert {n.throughput for n in res.lower.nodes.values()} == {0.0}
    assert res.lower.residual < 1e-6
    assert res.warnings


@pytest.mark.parametrize("method", ["auto", "milp"])
def test_conserving_loop(method):
    # filler: bottle + liquid -> full; dismantler: full -> bottle + liquid
    g = G()
    g.core("liq", 30), g.core("fill", 30), g.core("dis", 30), g.core("sink", 30)
    g.edge("liq_in", "liq", "fill", beta=1, alpha=1)
    g.edge("full", "fill", "dis", beta=1, alpha=1)
    g.edge("bottle", "dis", "fill", beta=1, alpha=1)
    g.edge("liq_out", "dis", "sink", beta=1, alpha=1)
    f, res = flows(g, method)
    assert f == approx({"liq_in": 30, "full": 30, "bottle": 30, "liq_out": 30})
    assert res.unique is False


@pytest.mark.parametrize("method", ["auto", "milp"])
def test_two_products_into_one_machine(method):
    # No directed cycle, but "A waits for B to clear, B waits for A to arrive" is also a
    # steady state. The running one is reported.
    g = G()
    g.core("src", 5), g.core("a", 30), g.core("b", 30), g.core("sink", 30)
    g.edge("in", "src", "a", beta=1, alpha=1)
    g.edge("p", "a", "b", beta=1, alpha=1)
    g.edge("q", "a", "b", beta=1, alpha=1)
    g.edge("out", "b", "sink", beta=1, alpha=1)
    f, res = flows(g, method)
    assert f == approx({"in": 5, "p": 5, "q": 5, "out": 5})
    assert res.unique is False


@pytest.mark.parametrize("method", METHODS)
def test_mismatched_byproduct_jams_the_line(method):
    # a makes p and q 1:1, b needs 2 p per q: q piles up, a stops, everything stops.
    g = G()
    g.core("src", 5), g.core("a", 30), g.core("b", 30), g.core("sink", 30)
    g.edge("in", "src", "a", beta=1, alpha=1)
    g.edge("p", "a", "b", beta=1, alpha=2)
    g.edge("q", "a", "b", beta=1, alpha=1)
    g.edge("out", "b", "sink", beta=1, alpha=1)
    f, res = flows(g, method)
    assert f == approx({"in": 0, "p": 0, "q": 0, "out": 0})
    if method != "iterate":
        assert res.unique is True


def test_ring_of_split_and_merge_without_a_core():
    # Nothing feeds or drains the ring, so any flow up to the belt speed goes round it. The
    # two states differ only on edges that touch no core.
    g = G()
    g.core("src", 30), g.core("sink", 30), g.edge("line", "src", "sink", beta=1, alpha=1)
    g.split("s"), g.merge("m"), g.edge("ring1", "s", "m"), g.edge("ring2", "m", "s")
    r = evaluate(g.dict())
    assert r.unique is False
    assert {e: x.flow for e, x in r.edges.items()} == {"line": 30, "ring1": 30, "ring2": 30}
    assert {e: x.flow for e, x in r.lower.edges.items()} == {"line": 30, "ring1": 0, "ring2": 0}


def test_four_to_one_from_splits_and_merges():
    # in -> m0 -> s1 (3 ways): two into m1 -> out4, one into s2 (2 ways): out1, and back to m0.
    g = G()
    g.core("in", 30), g.core("out4", 30), g.core("out1", 30)
    g.merge("m0"), g.split("s1"), g.split("s2"), g.merge("m1")
    g.edge("in", "in", "m0", beta=1), g.edge("all", "m0", "s1")
    g.edge("a", "s1", "m1"), g.edge("b", "s1", "m1"), g.edge("c", "s1", "s2")
    g.edge("four", "m1", "out4", alpha=1), g.edge("one", "s2", "out1", alpha=1), g.edge("back", "s2", "m0")
    for method in METHODS:
        r = evaluate(g.dict(), {"method": method})
        assert {e: x.flow for e, x in r.edges.items()} == pytest.approx(
            {"in": 25, "all": 30, "a": 10, "b": 10, "c": 10, "four": 20, "one": 5, "back": 5}
        )
    assert evaluate(g.dict()).unique is True


def test_tree_is_unique_without_any_milp():
    g = G()
    g.core("src", 30), g.core("sink", 30)
    g.edge("e", "src", "sink", beta=1, alpha=1)
    res = evaluate(g.dict())
    assert res.unique is True and res.method == "direct"


def random_forest(rng, n_cores):
    """Trees of cores, splits and merges, with the nodes listed in a random order."""
    g = G()
    fresh = iter(range(10**6))
    rate = lambda: rng.choice([6, 10, 20, 30, 60])

    def below(src, beta, depth):
        """What the edge out of `src` leads to (beta: src is a core)."""
        r = rng.random()
        if depth < 4 and r < 0.3:
            sp = f"s{next(fresh)}"
            g.split(sp), g.edge(f"e{next(fresh)}", src, sp, beta=beta, cap=rng.choice([30, 30, 12]))
            for _ in range(rng.choice([1, 2, 3])):
                below(sp, None, depth + 1)
        elif depth < 4 and r < 0.5:
            mg = f"m{next(fresh)}"
            g.merge(mg), g.edge(f"e{next(fresh)}", src, mg, beta=beta)
            for _ in range(rng.choice([1, 2])):
                above(mg, None, depth + 1)
            below(mg, None, depth + 1)
        else:
            c = f"c{next(fresh)}"
            g.core(c, rate()), g.edge(f"e{next(fresh)}", src, c, beta=beta, alpha=rng.choice([1, 2, 5]))
            if depth < 4:
                for _ in range(rng.choice([0, 1, 1, 2])):
                    above(c, rng.choice([1, 2, 5]), depth + 1)
                for _ in range(rng.choice([0, 1, 1, 2])):
                    below(c, rng.choice([1, 2]), depth + 1)

    def above(dst, alpha, depth):
        """What the edge into `dst` comes from (alpha: dst is a core)."""
        r = rng.random()
        if depth < 4 and r < 0.2:
            mg = f"m{next(fresh)}"
            g.merge(mg), g.edge(f"e{next(fresh)}", mg, dst, alpha=alpha)
            for _ in range(rng.choice([1, 2, 3])):
                above(mg, None, depth + 1)
        else:
            c = f"c{next(fresh)}"
            g.core(c, rate()), g.edge(f"e{next(fresh)}", c, dst, beta=rng.choice([1, 2]), alpha=alpha)
            if depth < 4:
                for _ in range(rng.choice([0, 1])):
                    above(c, rng.choice([1, 2, 5]), depth + 1)

    for _ in range(n_cores):
        c = f"c{next(fresh)}"
        g.core(c, rate())
        below(c, rng.choice([1, 2]), 0)
    rng.shuffle(g.nodes)
    return g


def test_forest_is_exact_in_two_passes():
    rng = random.Random(11)
    largest = 0
    for _ in range(200):
        g = random_forest(rng, rng.choice([1, 2, 3]))
        direct = evaluate(g.dict())
        assert direct.method == "direct" and direct.unique is True and direct.residual < 1e-9
        for other in ("iterate", "milp"):
            r = evaluate(g.dict(), {"method": other})
            for e, x in direct.edges.items():
                assert r.edges[e].flow == pytest.approx(x.flow, abs=1e-5)
        largest = max(largest, len(g.edges))
    assert largest > 30


# ------------------------------------------------------------------ methods agree


def random_graph(rng, n_cores):
    g = G()
    outs, ins = [], []
    for k in range(n_cores):
        g.core(f"c{k}", rng.choice([6, 10, 20, 30, 60]))
        n_in, n_out = rng.choice([(1, 1), (2, 1), (1, 2), (2, 2)])
        ins += [(f"c{k}", rng.choice([1, 2, 5]), k)] * n_in
        outs += [(f"c{k}", rng.choice([1, 2]), k)] * n_out
    rng.shuffle(outs), rng.shuffle(ins)
    fresh = iter(range(10**6))
    while outs:
        s, beta, ks = outs.pop()
        later = [x for x in ins if x[2] > ks]
        if not later:
            sink = f"sink{next(fresh)}"
            g.core(sink, 30), g.edge(f"e{next(fresh)}", s, sink, beta=beta, alpha=1)
        elif rng.random() < 0.4 and len(later) >= 2:
            sp = f"s{next(fresh)}"
            g.split(sp), g.edge(f"e{next(fresh)}", s, sp, beta=beta)
            for t in rng.sample(later, 2):
                ins.remove(t), g.edge(f"e{next(fresh)}", sp, t[0], alpha=t[1])
        else:
            t = rng.choice(later)
            ins.remove(t), g.edge(f"e{next(fresh)}", s, t[0], beta=beta, alpha=t[1])
    for t, alpha, _ in ins:
        src = f"src{next(fresh)}"
        g.core(src, rng.choice([10, 30])), g.edge(f"e{next(fresh)}", src, t, beta=1, alpha=alpha)
    return g


def test_iteration_and_milp_agree_on_random_graphs():
    rng = random.Random(3)
    checked = 0
    for _ in range(60):
        g = random_graph(rng, rng.choice([3, 5, 8]))
        by_milp = evaluate(g.dict(), {"method": "milp"})
        assert by_milp.residual < 1e-6
        if not by_milp.unique:
            continue
        by_iter = evaluate(g.dict(), {"method": "iterate"})
        if by_iter.warnings:
            continue
        checked += 1
        for e, r in by_milp.edges.items():
            assert by_iter.edges[e].flow == pytest.approx(r.flow, abs=1e-4)
    assert checked > 30


# ------------------------------------------------------------------ validation and API


def problems_of(graph):
    with pytest.raises(GraphError) as err:
        evaluate(graph)
    return " | ".join(err.value.problems)


def test_ports_live_on_the_core():
    graph = {
        "nodes": [
            {"id": "a", "kind": "core", "rate": 30, "outputs": {"x": 1}},
            {"id": "b", "kind": "core", "rate": 6, "inputs": {"x": 5}},
        ],
        "edges": [{"id": "e", "source": "a", "source_port": "x", "target": "b", "target_port": "x", "cap": 30}],
    }
    res = evaluate(graph)
    assert res.edges["e"].flow == pytest.approx(30)
    assert res.nodes["b"].throughput == pytest.approx(6) and res.nodes["a"].utilization == pytest.approx(1)


def test_every_port_needs_exactly_one_edge():
    core = lambda id, **ports: {"id": id, "kind": "core", "rate": 30, **ports}
    edge = lambda id, s, t, **ports: {"id": id, "source": s, "target": t, "cap": 30, **ports}
    text = problems_of({
        "nodes": [
            core("a", outputs={"x": 1, "spare": 1}),  # `spare` is left open
            core("b", inputs={"x": 1, "y": 1}),  # `y` is never supplied
            core("c", inputs={"x": 1}),
        ],
        "edges": [
            edge("e1", "a", "b", source_port="x", target_port="x"),
            edge("e2", "a", "c", source_port="x", target_port="x"),  # second edge on a.x
        ],
    })
    assert "node a: output port spare has 0 edges" in text
    assert "node a: output port x has 2 edges" in text
    assert "node b: input port y has 0 edges" in text


def test_malformed_graphs_are_rejected():
    text = problems_of({
        "nodes": [
            {"id": "a", "kind": "core", "rate": 30, "outputs": {"x": 1}},
            {"id": "s", "kind": "split", "inputs": {"x": 1}},
            {"id": "lonely", "kind": "core", "rate": 5},
            {"id": "norate", "kind": "core", "inputs": {"x": 1}},
        ],
        "edges": [
            {"id": "e1", "source": "a", "target": "s", "cap": 30},  # a is a core: needs source_port
            {"id": "e2", "source": "a", "source_port": "nope", "target": "s", "target_port": "x", "cap": 30},
            {"id": "e3", "source": "a", "source_port": "x", "target": "nowhere", "cap": 30},
        ],
    })
    for expected in (
        "e1: needs source_port",
        "e2: a has no output port nope",
        "e2: target_port given, but s is not a core",
        "unknown node nowhere",
        "node s: only cores have ports",
        "a split needs",
        "lonely: a core needs at least one port",
        "norate: a core needs a rate",
    ):
        assert expected in text


def test_unbounded_edge_is_rejected():
    g = G()
    g.split("s"), g.merge("m")
    g.edge("e1", "s", "m", cap=None), g.edge("e2", "m", "s", cap=None)
    with pytest.raises(GraphError, match="no finite bound"):
        evaluate(g.dict())


def test_api():
    g = G()
    g.core("src", 30), g.core("sink", 10)
    g.edge("e", "src", "sink", beta=1, alpha=1)
    client = TestClient(app)
    r = client.post("/evaluate", json={"graph": g.dict()})
    assert r.status_code == 200 and r.json()["edges"]["e"]["flow"] == pytest.approx(10)
    bad = {"nodes": [{"id": "a", "kind": "core", "outputs": {"x": 1}}], "edges": []}
    r = client.post("/evaluate", json={"graph": bad})
    assert r.status_code == 422 and "needs a rate" in str(r.json())


def test_core_with_rate_zero_never_runs():
    """As a source it offers nothing, as a sink it accepts nothing; every method agrees."""
    graph = {
        "nodes": [
            {"id": "src", "kind": "core", "rate": 30, "outputs": {"x": 1}},
            {"id": "dead_src", "kind": "core", "rate": 0, "outputs": {"x": 1}},
            {"id": "m", "kind": "merge"},
            {"id": "s", "kind": "split"},
            {"id": "sink", "kind": "core", "rate": 30, "inputs": {"x": 1}},
            {"id": "dead_sink", "kind": "core", "rate": 0, "inputs": {"x": 1}},
        ],
        "edges": [
            {"id": "e1", "source": "src", "source_port": "x", "target": "m", "cap": 30},
            {"id": "e2", "source": "dead_src", "source_port": "x", "target": "m"},
            {"id": "e3", "source": "m", "target": "s", "cap": 30},
            {"id": "e4", "source": "s", "target": "sink", "target_port": "x", "cap": 30},
            {"id": "e5", "source": "s", "target": "dead_sink", "target_port": "x"},
        ],
    }
    for method in ("auto", "iterate", "milp"):
        res = evaluate(graph, {"method": method})
        assert {e: x.flow for e, x in res.edges.items()} == {"e1": 30, "e2": 0, "e3": 30, "e4": 30, "e5": 0}
        assert res.nodes["dead_src"].utilization == 0 and res.nodes["dead_sink"].utilization == 0
        assert res.residual < 1e-9
