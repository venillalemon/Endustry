"""Lower and upper bounds on every o and a, pushed through the rules from both sides.

Every rule is monotone in each variable on its right-hand side: decreasing in what a split's
other branches accept and in what a merge's other branches offer (the branches share one
stream), increasing in everything else. So the upper bound of a variable follows from upper
bounds of the second kind and lower bounds of the first kind, and the other way round. Every
steady state stays inside the bounds after any number of updates.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from .model import Model
from .rules import level, update_node

STEP = 1e-11  # smaller changes are not passed on
CLOSED = 1e-9  # bounds this close count as one value
MAX_UPDATES = 300  # per node, on average

Side = tuple[list[float], list[float]]  # (o, a)


@dataclass
class Bounds:
    lo: Side
    hi: Side
    settled: bool  # False: stopped by MAX_UPDATES; still bounds, but not the limit

    def closed(self, k: int, e: int) -> bool:
        """k = 0: o_e, k = 1: a_e. Values that only fade towards 0 count as 0."""
        lo, hi = self.lo[k][e], self.hi[k][e]
        return hi - lo <= CLOSED or hi <= 1e-7

    def constants(self) -> tuple[dict[int, float], dict[int, float]]:
        """The variables that have one value in every steady state, as `tree_messages` gives them."""
        o, a = (
            {e: self.hi[k][e] if self.hi[k][e] > 1e-7 else 0.0 for e in range(len(self.hi[k])) if self.closed(k, e)}
            for k in (0, 1)
        )
        return o, a


def tighten(m: Model, offers: dict[int, float], accepts: dict[int, float]) -> Bounds:
    """`offers`, `accepts`: values already known, from `tree_messages`."""
    n_edges = m.n_edges
    lo: Side = ([offers.get(e, 0.0) for e in range(n_edges)], [accepts.get(e, 0.0) for e in range(n_edges)])
    hi: Side = ([offers.get(e, m.ub_o[e]) for e in range(n_edges)], [accepts.get(e, m.ub_a[e]) for e in range(n_edges)])
    known = (offers, accepts)

    queue = deque(n for n in range(m.n_nodes) if len(m.ins[n]) + len(m.outs[n]) > 1)
    waiting = [False] * m.n_nodes
    for n in queue:
        waiting[n] = True
    left = MAX_UPDATES * m.n_nodes
    while queue and left:
        left -= 1
        n = queue.popleft()
        waiting[n] = False
        # the variables n determines: a on its in-edges, o on its out-edges
        for k, e, low, high in _at_node(m, n, lo, hi):
            if e in known[k]:
                continue
            moved = False
            if low > lo[k][e] + STEP:
                lo[k][e], moved = min(low, hi[k][e]), True
            if high < hi[k][e] - STEP:
                hi[k][e], moved = max(high, lo[k][e]), True
            if moved:
                other = m.src[e] if k else m.dst[e]
                if not waiting[other] and len(m.ins[other]) + len(m.outs[other]) > 1:
                    waiting[other] = True
                    queue.append(other)
    return Bounds(lo, hi, not queue)


def _at_node(m: Model, n: int, lo: Side, hi: Side) -> list[tuple[int, int, float, float]]:
    """(0 for o or 1 for a, edge, lower, upper) for every variable that n determines."""
    ins, outs, kind = m.ins[n], m.outs[n], m.kind[n]
    if kind == "core":
        new = []
        for o, a in (lo, hi):
            o_new, a_new = {}, {}
            update_node(m, n, o, a, o_new, a_new)
            new.append((o_new, a_new))
        (lo_o, lo_a), (hi_o, hi_a) = new
        return [(1, i, lo_a[i], hi_a[i]) for i in ins] + [(0, j, lo_o[j], hi_o[j]) for j in outs]
    # `one` is the single edge, `many` the branches; `down` is what arrives on `one`, `back`
    # what comes back on the branches.
    one, many, down, back = (ins[0], outs, 0, 1) if kind == "split" else (outs[0], ins, 1, 0)
    cap = m.cap
    result = [(back, one, min(cap[one], sum(lo[back][k] for k in many)), min(cap[one], sum(hi[back][k] for k in many)))]
    for e in many:
        others = [k for k in many if k != e]
        result.append((
            down, e,
            min(cap[e], level(lo[down][one], [hi[back][k] for k in others])),
            min(cap[e], level(hi[down][one], [lo[back][k] for k in others])),
        ))
    return result


def extremes(m: Model, b: Bounds) -> tuple[Side, Side] | None:
    """The steady states with the largest and the smallest flow on every single edge, if `b` gives them.

    It does when no rule decreases in a variable that is still open: the upper bounds then
    depend on upper bounds only, so their limit is itself a steady state, and so is that of the
    lower bounds. This includes the case that nothing is open.
    """
    if not b.settled:
        return None
    open_ = [[not b.closed(k, e) for e in range(m.n_edges)] for k in (0, 1)]
    for n in range(m.n_nodes):
        many, back = (m.outs[n], 1) if m.kind[n] == "split" else (m.ins[n], 0)
        if m.kind[n] != "core" and len(many) > 1 and any(open_[back][e] for e in many):
            return None
    return b.hi, b.lo
