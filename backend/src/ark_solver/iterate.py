"""Fixed-point iteration on (o, a), starting from the upper bounds.

Starting from the top means every loop is assumed to be primed already. Sweeps alternate
direction so limits travel both ways quickly; if plain sweeps do not settle, the second
half of the budget uses averaged updates, which damps oscillation.
"""

from __future__ import annotations

from .model import Model
from .rules import apply, update_node


def solve(
    m: Model,
    tol: float,
    max_sweeps: int = 600,
    start: tuple[list[float], list[float]] | None = None,
) -> tuple[list[float], list[float], bool, int]:
    """Returns (o, a, converged, sweeps used)."""
    o, a = (list(start[0]), list(start[1])) if start else (list(m.ub_o), list(m.ub_a))
    order = list(range(m.n_nodes))
    half = max_sweeps // 2

    for sweep in range(1, max_sweeps + 1):
        if sweep <= half:
            before_o, before_a = list(o), list(a)
            for n in order if sweep % 2 else reversed(order):
                update_node(m, n, o, a, o, a)
            delta = max((abs(x - y) for x, y in zip(o + a, before_o + before_a)), default=0.0)
        else:
            o2, a2 = apply(m, o, a)
            delta = max((abs(x - y) for x, y in zip(o + a, o2 + a2)), default=0.0)
            o = [(x + y) / 2 for x, y in zip(o, o2)]
            a = [(x + y) / 2 for x, y in zip(a, a2)]
        if delta <= tol:
            return o, a, True, sweep
    return o, a, False, max_sweeps
