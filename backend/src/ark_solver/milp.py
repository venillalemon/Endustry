"""The same equations as rules.py, as a mixed-integer program for HiGHS.

Every `y = min(t_1..t_k)` becomes
    y <= t_i                      for all i
    y >= t_i - U_i * (1 - z_i)    z_i binary, U_i an upper bound of t_i
    sum_i z_i = 1
The unknowns are o and a (and the level of every split and merge). The flow is only needed
when there is an objective: on an edge that touches a core it is alpha * x or beta * x of
that core, which the equations make equal to min(o, a); only an edge between splits and
merges gets a variable f = min(o, a) of its own.

Conservation follows from the equations (docs/model.pdf has the proof; `rules.residual`
checks it on every result), so it changes no solution. With an objective, flow in = flow out
is added at every split and merge all the same: the relaxation does not know it, and without
it a ring of splits and merges can take a very long time to prove optimal.
"""

from __future__ import annotations

import highspy

from .model import INF, Model
from .rules import tree_messages

Term = tuple[object, float]  # (linear expression or constant, upper bound)


class _Builder:
    def __init__(self, time_limit_s: float, extra: dict[str, object]):
        h = highspy.Highs()
        h.setOptionValue("output_flag", False)
        h.setOptionValue("time_limit", float(time_limit_s))
        h.setOptionValue("mip_feasibility_tolerance", 1e-7)
        h.setOptionValue("mip_rel_gap", 0.0)
        h.setOptionValue("mip_abs_gap", 1e-6)
        for key, value in extra.items():
            h.setOptionValue(key, value)
        self.h = h

    def var(self, ub: float):
        return self.h.addVariable(lb=0.0, ub=ub)

    def set_min(self, target, terms: list[Term]) -> None:
        """Constrain target = min(terms). Infinite constants must already be dropped."""
        h = self.h
        const = min((t for t, _ in terms if isinstance(t, (int, float))), default=INF)
        cands: list[Term] = [(t, ub) for t, ub in terms if not isinstance(t, (int, float))]
        # A constant that is no smaller than the upper bound of some other term is never the
        # only minimum: leave it out.
        if const < min((ub for _, ub in cands), default=INF):
            cands.append((const, const))
        if len(cands) == 1:
            h.addConstr(target == cands[0][0])
            return
        zs = []
        for expr, ub in cands:
            z = h.addVariable(lb=0.0, ub=1.0, type=highspy.HighsVarType.kInteger)
            zs.append(z)
            if isinstance(expr, (int, float)):
                h.addConstr(target <= expr)
                h.addConstr(target - expr * z >= 0)
            else:
                h.addConstr(target - expr <= 0)
                h.addConstr(target - expr - ub * z >= -ub)
        h.addConstr(h.qsum(zs) == 1)


# The equations always have a solution (the update map is continuous on a box), so an
# "infeasible" verdict is numerical. Retry with settings that are slower but sturdier.
_RETRIES: list[dict[str, object]] = [
    {},
    {"presolve": "off"},
    {"presolve": "off", "mip_feasibility_tolerance": 1e-6, "primal_feasibility_tolerance": 1e-6},
]


def solve(m: Model, sense: str | None, time_limit_s: float,
          fixed: tuple[dict[int, float], dict[int, float]] | None = None) -> tuple[list[float], list[float], bool] | None:
    """sense: None (any solution), "max" or "min" (of total flow).

    Returns (o, a, proven optimal), or None if no solution was found in time.
    """
    offers, accepts = fixed if fixed is not None else tree_messages(m)
    for extra in _RETRIES:
        found = _solve(m, sense, time_limit_s, extra, offers, accepts)
        if found != "infeasible":
            return found
    return None


def _solve(m: Model, sense: str | None, time_limit_s: float, extra: dict[str, object],
           offers: dict[int, float], accepts: dict[int, float]):
    b = _Builder(time_limit_s, extra)
    h = b.h
    E = range(m.n_edges)
    o = [offers[e] if e in offers else b.var(m.ub_o[e]) for e in E]
    a = [accepts[e] if e in accepts else b.var(m.ub_a[e]) for e in E]
    f: list[object] = [None] * m.n_edges  # per edge: its flow, as an expression

    def finite(c: float) -> list[Term]:
        return [(c, c)] if c < INF else []

    for n in range(m.n_nodes):
        ins, outs, kind = m.ins[n], m.outs[n], m.kind[n]
        if kind == "core":
            X = m.rate[n]
            supply = {i: ((1.0 / m.alpha[i]) * o[i], m.ub_o[i] / m.alpha[i]) for i in ins}
            demand = {j: ((1.0 / m.beta[j]) * a[j], m.ub_a[j] / m.beta[j]) for j in outs}

            def scaled(c: float, terms: list[Term]) -> list[Term]:
                return [(c * t, c * ub) for t, ub in terms]

            x = b.var(X)
            b.set_min(x, [(X, X), *supply.values(), *demand.values()])
            for i in ins:
                if i not in accepts:
                    rest = [supply[k] for k in ins if k != i] + list(demand.values())
                    b.set_min(a[i], finite(m.cap[i]) + [(m.alpha[i] * X, m.alpha[i] * X)] + scaled(m.alpha[i], rest))
                f[i] = m.alpha[i] * x
            for j in outs:
                if j not in offers:
                    rest = list(supply.values()) + [demand[k] for k in outs if k != j]
                    b.set_min(o[j], finite(m.cap[j]) + [(m.beta[j] * X, m.beta[j] * X)] + scaled(m.beta[j], rest))
                f[j] = m.beta[j] * x
            continue

        # split and merge are mirror images: `one` is the single edge, `many` the fan side.
        if kind == "split":
            one, many = ins[0], outs
            total, total_ub = o[one], m.ub_o[one]  # what arrives
            side, side_ub = a, m.ub_a  # what each branch can take
            if one not in accepts:
                b.set_min(a[one], finite(m.cap[one]) + [(h.qsum([a[j] for j in many]), sum(m.ub_a[j] for j in many))])
            defined, fixed_many = o, offers
        else:
            one, many = outs[0], ins
            total, total_ub = a[one], m.ub_a[one]  # what can leave
            side, side_ub = o, m.ub_o  # what each branch can bring
            if one not in offers:
                b.set_min(o[one], finite(m.cap[one]) + [(h.qsum([o[i] for i in many]), sum(m.ub_o[i] for i in many))])
            defined, fixed_many = a, accepts
        for e in many:
            if e in fixed_many:
                continue
            others = [k for k in many if k != e]
            if others:
                level = b.var(total_ub)
                parts = []
                for k in others:
                    part = b.var(min(side_ub[k], total_ub))
                    b.set_min(part, [(side[k], side_ub[k]), (level, total_ub)])
                    parts.append(part)
                h.addConstr(h.qsum(parts) + level - total == 0)
                b.set_min(defined[e], finite(m.cap[e]) + [(level, total_ub)])
            else:
                b.set_min(defined[e], finite(m.cap[e]) + [(total, total_ub)])

    if sense is not None:
        for e in E:
            if f[e] is None:  # between splits and merges: no core fixes its flow
                f[e] = b.var(min(m.ub_o[e], m.ub_a[e]))
                b.set_min(f[e], [(o[e], m.ub_o[e]), (a[e], m.ub_a[e])])
        for n in range(m.n_nodes):
            if m.kind[n] != "core":  # conservation at splits and merges
                h.addConstr(h.qsum([f[i] for i in m.ins[n]]) - h.qsum([f[j] for j in m.outs[n]]) == 0)
    if sense == "max":
        h.maximize(h.qsum(f))
    elif sense == "min":
        h.minimize(h.qsum(f))
    else:
        h.run()

    if h.getModelStatus() == highspy.HighsModelStatus.kInfeasible:
        return "infeasible"
    if h.getInfo().primal_solution_status != 2:  # 2 = feasible point
        return None
    clip = lambda v, ub: min(max(v, 0.0), ub)
    return (
        [offers[e] if e in offers else clip(h.val(o[e]), m.ub_o[e]) for e in E],
        [accepts[e] if e in accepts else clip(h.val(a[e]), m.ub_a[e]) for e in E],
        h.getModelStatus() == highspy.HighsModelStatus.kOptimal,
    )
