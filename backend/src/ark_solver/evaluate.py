"""Entry point: Graph in, steady state out."""

from __future__ import annotations

from dataclasses import replace
from math import fsum

from . import iterate, milp
from .bounds import extremes, tighten
from .graph import EdgeResult, Graph, NodeResult, Options, Result, State
from .model import Model, build, components
from .rules import core_rate, flows, forest, residual, tree_messages

DIGITS = 6  # reported precision, units/min


def evaluate(graph: Graph | dict, options: Options | dict | None = None) -> Result:
    """Raises GraphError if the graph is malformed."""
    graph = graph if isinstance(graph, Graph) else Graph.model_validate(graph)
    opt = options if isinstance(options, Options) else Options.model_validate(options or {})
    m = build(graph)

    # Each connected piece is solved by itself: nothing passes between two pieces, and one MILP
    # over several of them searches the product of their cases.
    o, a = [0.0] * m.n_edges, [0.0] * m.n_edges
    low_o, low_a = [0.0] * m.n_edges, [0.0] * m.n_edges
    methods: set[str] = set()
    uniques: list[bool | None] = []
    warnings: list[str] = []
    for part, edges in components(m):
        solution, method, unique, lower, notes = _solve(part, opt)
        lower = lower or solution  # a piece with one steady state is the same in both
        for k, e in enumerate(edges):
            o[e], a[e], low_o[e], low_a[e] = solution[0][k], solution[1][k], lower[0][k], lower[1][k]
        methods.add(method)
        uniques.append(unique)
        warnings += [w for w in notes if w not in warnings]

    # A global pair of extrema requires both optima on every component.
    unique = None if None in uniques else all(uniques)
    if unique is False:
        warnings.append(
            "other steady states exist (a loop that must be primed, or a deadlock the "
            "line can be stuck in); the result is the one with the largest total flow, "
            "`lower` the smallest"
        )
    return Result(
        **_state(m, o, a).model_dump(),
        method=next(name for name in ("milp", "bounds", "iterate", "direct") if name in methods),  # the heaviest one used
        unique=unique,
        lower=_state(m, low_o, low_a) if unique is False else None,
        warnings=warnings,
    )


Solution = tuple[list[float], list[float]]


def _solve(m: Model, opt: Options) -> tuple[Solution, str, bool | None, Solution | None, list[str]]:
    """One connected graph: (o, a), the method used, unique, the smallest steady state if it differs, warnings."""
    warnings: list[str] = []
    lower: Solution | None = None
    solution: Solution | None = None
    method = opt.method

    if m.n_edges == 0 or m.n_edges == m.n_nodes - 1:  # m is connected
        unique: bool | None = True
        if opt.method == "auto":
            solution, method = forest(m), "direct"
    else:
        unique = None
        if opt.method != "iterate" and opt.check_unique:
            # the largest and the smallest solution: the answer and the uniqueness check in one
            fixed = tree_messages(m)
            found, bounded = None, m
            if opt.method == "auto":
                b = tighten(m, *fixed)
                found = extremes(m, b)
                fixed, bounded = b.constants(), replace(m, ub_o=b.hi[0], ub_a=b.hi[1])
            if found is not None:
                hi, lo = ((o, a, True) for o, a in found)
                used = "bounds"
            else:
                hi = milp.solve(bounded, "max", opt.time_limit_s, fixed)
                lo = milp.solve(bounded, "min", opt.time_limit_s, fixed)
                used = "milp"
            if hi is None or lo is None or not (hi[2] and lo[2]):
                warnings.append("uniqueness check hit the time limit")
                feasible = hi or lo
                if feasible is not None:
                    solution, method = _polish(m, feasible[0], feasible[1], opt.tol), used
            else:
                hi_flow, lo_flow = flows(hi[0], hi[1]), flows(lo[0], lo[1])
                # Subtract per edge so a large fixed flow cannot hide a small variable branch.
                unique = fsum(h - l for h, l in zip(hi_flow, lo_flow)) <= 1e-5
                if not unique:
                    lower = _polish(m, lo[0], lo[1], opt.tol)
                solution, method = _polish(m, hi[0], hi[1], opt.tol), used

    if solution is None and opt.method != "milp":
        o, a, converged, sweeps = iterate.solve(m, opt.tol)
        if converged or opt.method == "iterate":
            solution, method = (o, a), "iterate"
        if not converged and opt.method == "iterate":
            warnings.append(f"iteration did not converge in {sweeps} sweeps")

    if solution is None:
        found = milp.solve(m, None, opt.time_limit_s)
        if found is None:
            raise RuntimeError("no steady state found within the time limit")
        solution, method = _polish(m, found[0], found[1], opt.tol), "milp"

    return solution, method, unique, lower, warnings


def _polish(m: Model, o: list[float], a: list[float], tol: float) -> tuple[list[float], list[float]]:
    """Remove solver tolerance noise by iterating from the MILP point.

    Accepted only if it settles next to that point: an unstable steady state would
    otherwise drift to a different one.
    """
    o2, a2, converged, _ = iterate.solve(m, tol, max_sweeps=200, start=(o, a))
    moved = max((abs(x - y) for x, y in zip(o + a, o2 + a2)), default=0.0)
    if converged and moved <= 1e-4 and residual(m, o2, a2) <= residual(m, o, a):
        return o2, a2
    return o, a


def _state(m: Model, o: list[float], a: list[float]) -> State:
    f = flows(o, a)
    r = lambda v: round(v, DIGITS) + 0.0
    edges = {
        m.edge_ids[e]: EdgeResult(flow=r(f[e]), offer=r(o[e]), accept=r(a[e])) for e in range(m.n_edges)
    }
    nodes: dict[str, NodeResult] = {}
    for n in range(m.n_nodes):
        if m.kind[n] != "core":
            through = sum(f[i] for i in m.ins[n])
            nodes[m.node_ids[n]] = NodeResult(throughput=r(through))
            continue
        x = core_rate(m, n, o, a)
        nodes[m.node_ids[n]] = NodeResult(throughput=r(x), utilization=r(x / m.rate[n]) if m.rate[n] > 0 else 0.0)
    return State(residual=residual(m, o, a), edges=edges, nodes=nodes)
