"""Indexed form of a Graph, plus validation and upper bounds on every edge."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .graph import Graph, GraphError

INF = math.inf


@dataclass
class Model:
    node_ids: list[str]
    edge_ids: list[str]
    kind: list[str]  # per node
    rate: list[float]  # per node; X_n for cores, unused otherwise
    ins: list[list[int]]  # per node: in-edge indices
    outs: list[list[int]]  # per node: out-edge indices
    src: list[int]  # per edge
    dst: list[int]
    cap: list[float]  # INF = unlimited
    alpha: list[float]  # coefficient of the input port the edge plugs into (dst is a core)
    beta: list[float]  # coefficient of the output port the edge leaves from (src is a core)
    ub_o: list[float]  # valid upper bound on o_e
    ub_a: list[float]  # valid upper bound on a_e

    @property
    def n_nodes(self) -> int:
        return len(self.node_ids)

    @property
    def n_edges(self) -> int:
        return len(self.edge_ids)


def build(graph: Graph) -> Model:
    problems: list[str] = []
    node_ids = [n.id for n in graph.nodes]
    edge_ids = [e.id for e in graph.edges]
    if len(set(node_ids)) != len(node_ids):
        problems.append("duplicate node ids")
    if len(set(edge_ids)) != len(edge_ids):
        problems.append("duplicate edge ids")
    index = {nid: k for k, nid in enumerate(node_ids)}

    kind = [n.kind for n in graph.nodes]
    rate = [n.rate if n.rate is not None else INF for n in graph.nodes]
    ins: list[list[int]] = [[] for _ in node_ids]
    outs: list[list[int]] = [[] for _ in node_ids]
    src, dst, cap, alpha, beta = [], [], [], [], []

    # (node index, "in" | "out", port) -> number of edges plugged in
    plugged: dict[tuple[int, str, str], int] = {}
    for n, node in enumerate(graph.nodes):
        if node.kind != "core":
            if node.inputs or node.outputs:
                problems.append(f"node {node.id}: only cores have ports")
            continue
        if node.rate is None:
            problems.append(f"node {node.id}: a core needs a rate")
        if not node.inputs and not node.outputs:
            problems.append(f"node {node.id}: a core needs at least one port")
        plugged.update({(n, "in", p): 0 for p in node.inputs})
        plugged.update({(n, "out", p): 0 for p in node.outputs})

    def coefficient(e, n: int, side: str, port: str | None) -> float:
        """The port's coefficient, or 1.0 where there is none (non-cores, or after an error)."""
        node = graph.nodes[n]
        end = "source" if side == "out" else "target"
        if node.kind != "core":
            if port is not None:
                problems.append(f"edge {e.id}: {end}_port given, but {node.id} is not a core")
            return 1.0
        if port is None:
            problems.append(f"edge {e.id}: needs {end}_port ({end} {node.id} is a core)")
            return 1.0
        if (n, side, port) not in plugged:
            problems.append(f"edge {e.id}: {node.id} has no {'output' if side == 'out' else 'input'} port {port}")
            return 1.0
        plugged[(n, side, port)] += 1
        return (node.outputs if side == "out" else node.inputs)[port]

    for k, e in enumerate(graph.edges):
        s, t = index.get(e.source), index.get(e.target)
        if s is None or t is None:
            problems.append(f"edge {e.id}: unknown node {e.source if s is None else e.target}")
            continue
        if s == t:
            problems.append(f"edge {e.id}: connects node {e.source} to itself")
        src.append(s)
        dst.append(t)
        cap.append(e.cap if e.cap is not None else INF)
        beta.append(coefficient(e, s, "out", e.source_port))
        alpha.append(coefficient(e, t, "in", e.target_port))
        outs[s].append(len(src) - 1)
        ins[t].append(len(src) - 1)

    for (n, side, port), count in plugged.items():
        if count != 1:
            kind_name = "output" if side == "out" else "input"
            problems.append(f"node {node_ids[n]}: {kind_name} port {port} has {count} edges, needs exactly 1")
    for n, node in enumerate(graph.nodes):
        if node.kind == "split":
            if len(ins[n]) != 1 or not outs[n]:
                problems.append(f"node {node.id}: a split needs exactly 1 in-edge and at least 1 out-edge")
        elif node.kind == "merge" and (len(outs[n]) != 1 or not ins[n]):
            problems.append(f"node {node.id}: a merge needs exactly 1 out-edge and at least 1 in-edge")
    if problems:
        raise GraphError(problems)

    m = Model(node_ids, edge_ids, kind, rate, ins, outs, src, dst, cap, alpha, beta, [], [])
    m.ub_o, m.ub_a = _bounds(m)
    unbounded = [m.edge_ids[e] for e in range(m.n_edges) if m.ub_o[e] == INF or m.ub_a[e] == INF]
    if unbounded:
        raise GraphError([f"edges with no finite bound (give them a cap): {unbounded}"])
    return m


def _bounds(m: Model) -> tuple[list[float], list[float]]:
    """Propagate caps and core rates. Any number of passes yields valid bounds."""
    ub_o = [INF] * m.n_edges
    ub_a = [INF] * m.n_edges
    for _ in range(m.n_edges + 2):
        changed = False
        for e in range(m.n_edges):
            s, t = m.src[e], m.dst[e]
            if m.kind[s] == "core":
                o = m.beta[e] * m.rate[s]
            elif m.kind[s] == "split":
                o = ub_o[m.ins[s][0]]
            else:
                o = sum(ub_o[i] for i in m.ins[s])
            if m.kind[t] == "core":
                a = m.alpha[e] * m.rate[t]
            elif m.kind[t] == "merge":
                a = ub_a[m.outs[t][0]]
            else:
                a = sum(ub_a[j] for j in m.outs[t])
            o, a = min(o, m.cap[e]), min(a, m.cap[e])
            if o < ub_o[e] or a < ub_a[e]:
                ub_o[e], ub_a[e] = min(o, ub_o[e]), min(a, ub_a[e])
                changed = True
        if not changed:
            break
    return ub_o, ub_a


def components(m: Model) -> list[tuple[Model, list[int]]]:
    """The connected pieces of the graph, each as a model of its own, with its edges' indices in `m`.

    Nothing passes between two pieces, so each has its own steady states. The bounds are taken
    over from `m`: they only ever travel along edges.
    """
    piece = list(range(m.n_nodes))

    def find(x: int) -> int:
        while piece[x] != x:
            piece[x] = piece[piece[x]]
            x = piece[x]
        return x

    for e in range(m.n_edges):
        piece[find(m.src[e])] = find(m.dst[e])
    nodes_of: dict[int, list[int]] = {}
    for n in range(m.n_nodes):
        nodes_of.setdefault(find(n), []).append(n)
    if len(nodes_of) <= 1:
        return [(m, list(range(m.n_edges)))]
    edges_of: dict[int, list[int]] = {root: [] for root in nodes_of}
    for e in range(m.n_edges):
        edges_of[find(m.src[e])].append(e)

    parts = []
    for root, nodes in nodes_of.items():
        edges = edges_of[root]
        node_at = {n: k for k, n in enumerate(nodes)}
        edge_at = {e: k for k, e in enumerate(edges)}
        parts.append((Model(
            [m.node_ids[n] for n in nodes], [m.edge_ids[e] for e in edges],
            [m.kind[n] for n in nodes], [m.rate[n] for n in nodes],
            [[edge_at[e] for e in m.ins[n]] for n in nodes], [[edge_at[e] for e in m.outs[n]] for n in nodes],
            [node_at[m.src[e]] for e in edges], [node_at[m.dst[e]] for e in edges],
            [m.cap[e] for e in edges], [m.alpha[e] for e in edges], [m.beta[e] for e in edges],
            [m.ub_o[e] for e in edges], [m.ub_a[e] for e in edges],
        ), edges))
    return parts
