"""Entry point: Graph in, steady state out."""

from __future__ import annotations

from . import iterate, milp
from .graph import EdgeResult, Graph, NodeResult, Options, Result, State
from .model import Model, build, is_forest
from .rules import core_rate, flows, forest, residual

DIGITS = 6  # reported precision, units/min


def evaluate(graph: Graph | dict, options: Options | dict | None = None) -> Result:
    """Raises GraphError if the graph is malformed."""
    graph = graph if isinstance(graph, Graph) else Graph.model_validate(graph)
    opt = options if isinstance(options, Options) else Options.model_validate(options or {})
    m = build(graph)
    warnings: list[str] = []
    lower: tuple[list[float], list[float]] | None = None
    solution: tuple[list[float], list[float]] | None = None
    method = opt.method

    if is_forest(m):  # no cycle even ignoring direction: exactly one steady state
        unique: bool | None = True
        if opt.method == "auto":
            solution, method = forest(m), "direct"
    else:
        unique = None
        if opt.method != "iterate" and opt.check_unique:
            # the largest and the smallest solution: the answer and the uniqueness check in one
            hi = milp.solve(m, "max", opt.time_limit_s)
            lo = milp.solve(m, "min", opt.time_limit_s)
            if hi is None or lo is None or not (hi[2] and lo[2]):
                warnings.append("uniqueness check hit the time limit")
            else:
                hi_flow, lo_flow = flows(hi[0], hi[1]), flows(lo[0], lo[1])
                unique = sum(hi_flow) - sum(lo_flow) <= 1e-5 * max(1.0, sum(hi_flow))
                if not unique:
                    lower = _polish(m, lo[0], lo[1], opt.tol)
                    warnings.append(
                        "other steady states exist (a loop that must be primed, or a deadlock the "
                        "line can be stuck in); the result is the one with the largest total flow, "
                        "`lower` the smallest"
                    )
                solution, method = _polish(m, hi[0], hi[1], opt.tol), "milp"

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

    return Result(
        **_state(m, *solution).model_dump(),
        method=method,
        unique=unique,
        lower=_state(m, *lower) if lower else None,
        warnings=warnings,
    )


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
    eps = 10 ** -DIGITS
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
        limited = x < m.rate[n] - eps
        nodes[m.node_ids[n]] = NodeResult(
            throughput=r(x),
            utilization=r(x / m.rate[n]) if m.rate[n] > 0 else 0.0,
            starved_by=[m.edge_ids[i] for i in m.ins[n] if limited and o[i] / m.alpha[i] <= x + eps],
            blocked_by=[m.edge_ids[j] for j in m.outs[n] if limited and a[j] / m.beta[j] <= x + eps],
        )
    return State(residual=residual(m, o, a), edges=edges, nodes=nodes)
