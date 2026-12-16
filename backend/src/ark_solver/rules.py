"""The model equations, written once as a direct computation.

Per edge e:   f_e = min(o_e, a_e)
Every o_e is defined by its source node and every a_e by its target node:

core n      x_n = min(X_n, min_{i in In} o_i/alpha_i, min_{j in Out} a_j/beta_j)
            a_i = min(cap_i, alpha_i * min(X_n, min_{k in In, k != i} o_k/alpha_k, min_{j in Out} a_j/beta_j))
            o_j = min(cap_j, beta_j  * min(X_n, min_{i in In} o_i/alpha_i, min_{k in Out, k != j} a_k/beta_k))

split n     a_i = min(cap_i, sum_{j in Out} a_j)                       i = the in-edge
            o_j = min(cap_j, L),  sum_{k in Out, k != j} min(a_k, L) + L = o_i

merge n     o_j = min(cap_j, sum_{i in In} o_i)                        j = the out-edge
            a_i = min(cap_i, L),  sum_{k in In, k != i} min(o_k, L) + L = a_j

The iteration applies these as updates; the MILP encodes the same equations; `residual`
checks any candidate solution against them.
"""

from __future__ import annotations

from collections import deque

from .model import INF, Model


def level(total: float, others: list[float]) -> float:
    """Solve  sum_k min(others_k, L) + L = total  for L (the round-robin share)."""
    saturated = 0.0
    remaining = len(others) + 1
    for c in sorted(others):
        share = (total - saturated) / remaining
        if share <= c:
            return share
        saturated += c
        remaining -= 1
    return total - saturated


def _min_excluding(values: list[float]) -> list[float]:
    """For each position, the min of all the other values (INF if there are none)."""
    n = len(values)
    out = [INF] * n
    acc = INF
    for k in range(n):
        out[k] = acc
        acc = min(acc, values[k])
    acc = INF
    for k in range(n - 1, -1, -1):
        out[k] = min(out[k], acc)
        acc = min(acc, values[k])
    return out


def update_node(m: Model, n: int, o: list[float], a: list[float], o_new: list[float], a_new: list[float]) -> None:
    """Write a_e for the in-edges of n and o_e for its out-edges."""
    ins, outs = m.ins[n], m.outs[n]
    kind = m.kind[n]
    if kind == "core":
        supply = [o[i] / m.alpha[i] for i in ins]
        demand = [a[j] / m.beta[j] for j in outs]
        all_supply = min(supply, default=INF)
        all_demand = min(demand, default=INF)
        for i, rest in zip(ins, _min_excluding(supply)):
            a_new[i] = min(m.cap[i], m.alpha[i] * min(m.rate[n], rest, all_demand))
        for j, rest in zip(outs, _min_excluding(demand)):
            o_new[j] = min(m.cap[j], m.beta[j] * min(m.rate[n], all_supply, rest))
    elif kind == "split":
        i = ins[0]
        accepts = [a[j] for j in outs]
        total = o[i]
        a_new[i] = min(m.cap[i], sum(accepts))
        for pos, j in enumerate(outs):
            o_new[j] = min(m.cap[j], level(total, accepts[:pos] + accepts[pos + 1 :]))
    else:
        j = outs[0]
        offers = [o[i] for i in ins]
        total = a[j]
        o_new[j] = min(m.cap[j], sum(offers))
        for pos, i in enumerate(ins):
            a_new[i] = min(m.cap[i], level(total, offers[:pos] + offers[pos + 1 :]))


def tree_messages(m: Model) -> tuple[dict[int, float], dict[int, float]]:
    """Offers and accepts determined by peeling leaves, directed towards the remaining graph."""
    remaining = [set(ins + outs) for ins, outs in zip(m.ins, m.outs)]
    leaves = deque(n for n, edges in enumerate(remaining) if len(edges) == 1)
    o, a = m.ub_o.copy(), m.ub_a.copy()
    offers, accepts = {}, {}
    while leaves:
        n = leaves.popleft()
        if not remaining[n]:  # the other end of the last edge of a tree was processed first
            continue
        e = remaining[n].pop()
        # Only the message on e is final. It depends solely on the other incident edges,
        # whose incoming messages were computed at earlier leaves.
        update_node(m, n, o, a, o, a)
        if m.src[e] == n:
            offers[e] = o[e]
            neighbour = m.dst[e]
        else:
            accepts[e] = a[e]
            neighbour = m.src[e]
        remaining[neighbour].remove(e)
        if len(remaining[neighbour]) == 1:
            leaves.append(neighbour)
    return offers, accepts


def forest(m: Model) -> tuple[list[float], list[float]]:
    """The exact solution of a graph with no cycle (ignoring edge directions), in two passes.

    What a node sends along an edge (o if it is the source, a if it is the target) depends on
    what the node's other edges bring it, never on that edge itself. So with each tree hung
    from a root: leaves to root settles everything that points towards the root, then root
    to leaves settles everything that points away from it.
    """
    order: list[int] = []  # every tree breadth first from its root: a node comes after its parent
    seen = [False] * m.n_nodes
    for root in range(m.n_nodes):
        if seen[root]:
            continue
        seen[root] = True
        order.append(root)
        k = len(order) - 1
        while k < len(order):
            v = order[k]
            k += 1
            for w in [m.src[e] for e in m.ins[v]] + [m.dst[e] for e in m.outs[v]]:
                if not seen[w]:
                    seen[w] = True
                    order.append(w)
    o, a = list(m.ub_o), list(m.ub_a)
    for n in reversed(order):
        update_node(m, n, o, a, o, a)
    for n in order:
        update_node(m, n, o, a, o, a)
    return o, a


def apply(m: Model, o: list[float], a: list[float]) -> tuple[list[float], list[float]]:
    o_new, a_new = list(o), list(a)
    for n in range(m.n_nodes):
        update_node(m, n, o, a, o_new, a_new)
    return o_new, a_new


def flows(o: list[float], a: list[float]) -> list[float]:
    return [min(x, y) for x, y in zip(o, a)]


def core_rate(m: Model, n: int, o: list[float], a: list[float]) -> float:
    return min(
        m.rate[n],
        min((o[i] / m.alpha[i] for i in m.ins[n]), default=INF),
        min((a[j] / m.beta[j] for j in m.outs[n]), default=INF),
    )


def residual(m: Model, o: list[float], a: list[float]) -> float:
    """Largest violation of the defining equations and of conservation."""
    o2, a2 = apply(m, o, a)
    worst = max((abs(x - y) for x, y in zip(o + a, o2 + a2)), default=0.0)
    f = flows(o, a)
    for n in range(m.n_nodes):
        if m.kind[n] == "core":
            x = core_rate(m, n, o, a)
            for i in m.ins[n]:
                worst = max(worst, abs(f[i] - m.alpha[i] * x))
            for j in m.outs[n]:
                worst = max(worst, abs(f[j] - m.beta[j] * x))
        else:
            worst = max(worst, abs(sum(f[i] for i in m.ins[n]) - sum(f[j] for j in m.outs[n])))
    return worst
