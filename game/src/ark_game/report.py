"""Evaluate a layout and describe the result in game terms."""

from __future__ import annotations

from collections import defaultdict

from pydantic import BaseModel

from ark_solver import evaluate

from .compile import Compiled, compile_layout, link_cap
from .layout import Layout
from .pack import GamePack, load_pack

EPS = 1e-6


class NodeReport(BaseModel):
    id: str
    type: str
    recipe: str | None = None
    machine: str | None = None  # machine id from the pack
    rate: float  # machine: runs/min; everything else: units/min
    utilization: float | None = None  # rate / max rate; None for splitters and convergers
    state: str | None = None  # full | starved | blocked | starved+blocked | idle
    starved_by: list[str] = []  # items it is short of
    blocked_by: list[str] = []  # items it cannot get rid of


class LinkReport(BaseModel):
    id: str
    source: str
    target: str
    item: str | None  # None: nothing feeds this link, so it carries nothing
    flow: float
    cap: float
    offer: float  # what the source could send
    accept: float  # what the target could take


class PowerReport(BaseModel):
    base_w: float
    demand_w: float  # every machine at nameplate draw
    generated_w: float  # thermal banks, scaled by how much of the time they burn
    ok: bool


class StateReport(BaseModel):
    """One steady state of the line."""

    nodes: list[NodeReport]
    links: list[LinkReport]
    depot: dict[str, float]  # item -> net units/min into the depot (negative: drawn down)
    power: PowerReport


class LayoutReport(StateReport):
    """The steady state with the most flow, and `lower`, the one with the least, if they differ."""

    game: str
    unique: bool | None
    lower: StateReport | None = None
    warnings: list[str] = []


def evaluate_layout(layout: Layout | dict, pack: GamePack | None = None, options: dict | None = None) -> LayoutReport:
    """Raises LayoutError if the layout cannot be built as described."""
    layout = layout if isinstance(layout, Layout) else Layout.model_validate(layout)
    pack = pack or load_pack(layout.game)
    compiled = compile_layout(layout, pack)
    result = evaluate(compiled.graph, options)
    return LayoutReport(
        **_state(layout, pack, compiled, result).model_dump(),
        game=pack.id,
        unique=result.unique,
        lower=_state(layout, pack, compiled, result.lower) if result.lower else None,
        warnings=result.warnings,
    )


def _state(layout: Layout, pack: GamePack, compiled: Compiled, result) -> StateReport:
    links: list[LinkReport] = []
    for lid, link in zip(compiled.link_ids, layout.links):
        e = result.edges[lid]
        item = compiled.edge_item.get(lid)
        links.append(LinkReport(
            id=lid, source=link.source, target=link.target, item=item,
            flow=e.flow, cap=link_cap(pack, item), offer=e.offer, accept=e.accept,
        ))

    nodes: list[NodeReport] = []
    demand = generated = 0.0
    for n in layout.nodes:
        r = result.nodes[n.id]
        if r.utilization is None:  # splitter, converger: no rate of its own
            nodes.append(NodeReport(id=n.id, type=n.type, rate=r.throughput))
            continue
        starved = sorted({compiled.edge_item[e] for e in r.starved_by if e in compiled.edge_item})
        blocked = sorted({compiled.edge_item[e] for e in r.blocked_by if e in compiled.edge_item})
        if r.utilization >= 1 - EPS:
            state = "full"
        else:
            state = "+".join(s for s, on in (("starved", starved), ("blocked", blocked)) if on) or "idle"
        if n.type != "machine":  # depot port, limiter
            nodes.append(NodeReport(id=n.id, type=n.type, rate=r.throughput, utilization=r.utilization,
                                    state=state, starved_by=starved, blocked_by=blocked))
            continue
        recipe = pack.recipe(n.recipe)
        machine = pack.machine(recipe.machine)
        nodes.append(NodeReport(
            id=n.id, type=n.type, recipe=recipe.id, machine=recipe.machine, rate=r.throughput,
            utilization=r.utilization, state=state, starved_by=starved, blocked_by=blocked,
        ))
        demand += machine.power_w if machine else 0.0
        generated += recipe.power_out_w * r.utilization

    base = pack.defaults.get("base_power_w", 0.0)
    return StateReport(
        nodes=nodes,
        links=links,
        depot=_depot(layout, links),
        power=PowerReport(base_w=base, demand_w=demand, generated_w=round(generated, 6),
                          ok=demand <= base + generated + EPS),
    )


def _depot(layout: Layout, links: list[LinkReport]) -> dict[str, float]:
    kind = {n.id: n.type for n in layout.nodes}
    net: dict[str, float] = defaultdict(float)
    for link in links:
        if link.item is None:
            continue
        if kind[link.target] == "depot_in":
            net[link.item] += link.flow
        if kind[link.source] == "depot_out":
            net[link.item] -= link.flow
    return {item: round(v, 6) + 0.0 for item, v in sorted(net.items())}
