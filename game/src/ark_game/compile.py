"""Layout -> solver graph.

The solver only knows cores, splits and merges. Each facility becomes:

    splitter / converger   one split / merge
    depot_out              a core with one output port "out", coefficient 1
    depot_in               a core with one input port "in", coefficient 1
    limiter                a core with ports "in" and "out", passing 1 -> 1 at its rate
    machine                a core running the recipe: one port per item, named after the
                           item, with the recipe quantity as coefficient. An item that
                           arrives on several links goes through a merge first, a product
                           that leaves on several links through a split afterwards; the
                           edge between that merge or split and the core is capped at
                           the sum of those links' caps.

An end with nothing connected is not an error. Where a link is missing, a dead end is put:
a core with rate 0, so that an input nothing supplies is offered 0 and a product with
nowhere to go is accepted at 0. A link whose item cannot be known because nothing feeds it
carries nothing and has no item.

Graph ids: a facility keeps its id; a link keeps its id; the extra node and edge for
item X of machine M are both called "M/in/X" or "M/out/X", those of a dead end at another
facility F "F/in" or "F/out".
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .layout import Layout, Link
from .pack import GamePack

LOGISTICS = ("splitter", "converger", "limiter")


class LayoutError(ValueError):
    """The layout cannot be built as described. `problems` lists every issue found."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass
class Compiled:
    graph: dict  # what ark_solver.evaluate takes
    link_ids: list[str]  # by position in layout.links
    edge_item: dict[str, str] = field(default_factory=dict)  # graph edge -> item id, where it is known


def compile_layout(layout: Layout, pack: GamePack) -> Compiled:
    problems: list[str] = []
    nodes = {n.id: n for n in layout.nodes}
    if len(nodes) != len(layout.nodes):
        problems.append("duplicate node ids")
    link_ids = [link.id or f"l{k}" for k, link in enumerate(layout.links)]
    if len(set(link_ids)) != len(link_ids):
        problems.append("duplicate link ids")

    recipes = {}
    for n in layout.nodes:
        if n.type == "machine":
            recipes[n.id] = pack.recipe(n.recipe)
            if recipes[n.id] is None:
                problems.append(f"{n.id}: unknown recipe {n.recipe}")
        elif n.type == "depot_out" and pack.item(n.item) is None:
            problems.append(f"{n.id}: unknown item {n.item}")
    for lid, link in zip(link_ids, layout.links):
        for end in (link.source, link.target):
            if end not in nodes:
                problems.append(f"link {lid}: unknown node {end}")
        if link.item is not None and pack.item(link.item) is None:
            problems.append(f"link {lid}: unknown item {link.item}")
    if problems:
        raise LayoutError(problems)

    items = _infer_items(layout, link_ids, nodes, recipes, problems)
    if problems:
        raise LayoutError(problems)

    into: dict[str, list[int]] = defaultdict(list)
    out_of: dict[str, list[int]] = defaultdict(list)
    for k, link in enumerate(layout.links):
        out_of[link.source].append(k)
        into[link.target].append(k)

    g_nodes: list[dict] = []
    g_edges: list[dict] = []
    edge_item: dict[str, str] = {}
    # per link: the graph node at each end, and the port it plugs into if that node is a core
    src_end: dict[int, tuple[str, str | None]] = {}
    dst_end: dict[int, tuple[str, str | None]] = {}
    port_rate = pack.defaults.get("depot_port_rate", 30.0)

    for n in layout.nodes:
        ins, outs = into[n.id], out_of[n.id]
        if n.type == "machine":
            _machine(n, recipes[n.id], ins, outs, items, link_ids, pack, problems,
                     g_nodes, g_edges, edge_item, src_end, dst_end)
            continue
        most_in, most_out = {
            "splitter": (1, 3), "converger": (3, 1), "limiter": (1, 1), "depot_out": (0, 1), "depot_in": (1, 0),
        }[n.type]
        if len(ins) > most_in or len(outs) > most_out:
            problems.append(
                f"{n.id}: a {n.type} takes at most {most_in} in and {most_out} out, "
                f"has {len(ins)} in and {len(outs)} out"
            )
            continue
        carried = {items[k] for k in ins + outs} - {None}
        if len(carried) > 1:
            problems.append(f"{n.id}: carries several items {sorted(carried)}; mixed belts are not supported")
        if n.type == "depot_out" and outs and items[outs[0]] != n.item:
            problems.append(f"{n.id}: hands out {n.item}, but its link is marked {items[outs[0]]}")
        if n.type == "depot_in" and ins and items[ins[0]] and pack.item(items[ins[0]]).kind != "solid":
            problems.append(f"{n.id}: {items[ins[0]]} is not a solid and cannot enter the depot")
        is_core = n.type not in ("splitter", "converger")
        if n.type == "splitter":
            g_nodes.append({"id": n.id, "kind": "split"})
        elif n.type == "converger":
            g_nodes.append({"id": n.id, "kind": "merge"})
        else:
            g_nodes.append({
                "id": n.id, "kind": "core", "rate": n.rate if n.type == "limiter" else port_rate,
                "inputs": {"in": 1.0} if most_in else {}, "outputs": {"out": 1.0} if most_out else {},
            })
        if most_in and not ins:
            _dead_end(g_nodes, g_edges, f"{n.id}/in", n.id, "in", "in" if is_core else None)
        if most_out and not outs:
            _dead_end(g_nodes, g_edges, f"{n.id}/out", n.id, "out", "out" if is_core else None)
        for k in ins:
            dst_end[k] = (n.id, "in" if is_core else None)
        for k in outs:
            src_end[k] = (n.id, "out" if is_core else None)
    if problems:
        raise LayoutError(problems)

    for k, lid in enumerate(link_ids):
        (s, s_port), (t, t_port) = src_end[k], dst_end[k]
        g_edges.append(_edge(lid, s, t, link_cap(pack, items[k]), s_port, t_port))
        if items[k]:
            edge_item[lid] = items[k]
    return Compiled({"nodes": g_nodes, "edges": g_edges}, link_ids, edge_item)


def link_cap(pack: GamePack, item: str | None) -> float:
    """What one belt or pipe carries a minute. A link that carries nothing counts as a belt."""
    return pack.transport[pack.item(item).kind if item else "solid"]


def _dead_end(g_nodes: list[dict], g_edges: list[dict], id: str, node: str, side: str, port: str | None) -> None:
    """Nothing is connected on this side of `node`: "in", nothing arrives; "out", nothing can leave."""
    if side == "in":
        g_nodes.append({"id": id, "kind": "core", "rate": 0.0, "inputs": {}, "outputs": {"out": 1.0}})
        g_edges.append(_edge(id, id, node, None, "out", port))
    else:
        g_nodes.append({"id": id, "kind": "core", "rate": 0.0, "inputs": {"in": 1.0}, "outputs": {}})
        g_edges.append(_edge(id, node, id, None, port, "in"))


def _edge(id: str, source: str, target: str, cap: float | None, source_port: str | None, target_port: str | None) -> dict:
    edge = {"id": id, "source": source, "target": target, "cap": cap}
    if source_port is not None:
        edge["source_port"] = source_port
    if target_port is not None:
        edge["target_port"] = target_port
    return edge


def _machine(n, recipe, ins, outs, items, link_ids, pack, problems, g_nodes, g_edges, edge_item, src_end, dst_end):
    machine = pack.machine(recipe.machine)
    consumed = _totals(recipe.inputs)
    produced = _totals(recipe.outputs)
    by_item_in: dict[str, list[int]] = defaultdict(list)
    by_item_out: dict[str, list[int]] = defaultdict(list)
    for k in ins:
        by_item_in[items[k]].append(k)
    for k in outs:
        by_item_out[items[k]].append(k)

    ok = True
    for item in by_item_in.keys() - consumed.keys():
        problems.append(f"{n.id}: receives {item}, which recipe {recipe.id} does not use")
        ok = False
    for item in by_item_out.keys() - produced.keys():
        problems.append(f"{n.id}: link carries {item}, which recipe {recipe.id} does not make")
        ok = False
    if machine and machine.ports:
        used = defaultdict(int)
        for k in ins:
            used["belt_in" if pack.item(items[k]).kind == "solid" else "pipe_in"] += 1
        for k in outs:
            used["belt_out" if pack.item(items[k]).kind == "solid" else "pipe_out"] += 1
        for port, count in used.items():
            limit = getattr(machine.ports, port)
            if count > limit:
                problems.append(f"{n.id}: uses {count} {port.replace('_', ' ')} ports, {recipe.machine} has {limit}")
                ok = False
    if not ok:
        return

    g_nodes.append({
        "id": n.id, "kind": "core", "rate": 60.0 / recipe.time_s * n.speed,
        "inputs": consumed, "outputs": produced,
    })
    for item in sorted(consumed.keys() - by_item_in.keys()):  # nothing supplies it
        _dead_end(g_nodes, g_edges, f"{n.id}/in/{item}", n.id, "in", item)
        edge_item[f"{n.id}/in/{item}"] = item
    for item in sorted(produced.keys() - by_item_out.keys()):  # it has nowhere to go
        _dead_end(g_nodes, g_edges, f"{n.id}/out/{item}", n.id, "out", item)
        edge_item[f"{n.id}/out/{item}"] = item
    for item, links in by_item_in.items():
        if len(links) == 1:
            dst_end[links[0]] = (n.id, item)
            continue
        extra = f"{n.id}/in/{item}"
        g_nodes.append({"id": extra, "kind": "merge"})
        g_edges.append(_edge(extra, extra, n.id, len(links) * link_cap(pack, item), None, item))
        edge_item[extra] = item
        for k in links:
            dst_end[k] = (extra, None)
    for item, links in by_item_out.items():
        if len(links) == 1:
            src_end[links[0]] = (n.id, item)
            continue
        extra = f"{n.id}/out/{item}"
        g_nodes.append({"id": extra, "kind": "split"})
        g_edges.append(_edge(extra, n.id, extra, len(links) * link_cap(pack, item), item, None))
        edge_item[extra] = item
        for k in links:
            src_end[k] = (extra, None)


def _totals(quantities) -> dict[str, float]:
    totals: dict[str, float] = defaultdict(float)
    for q in quantities:
        if q.qty > 0:
            totals[q.item] += q.qty
    return dict(totals)


def _infer_items(layout: Layout, link_ids, nodes, recipes, problems) -> list[str | None]:
    """Work out what every link carries, starting from the links that say so or leave no choice.

    None: a link between logistics pieces that nothing feeds. It carries nothing.
    """
    links: list[Link] = layout.links
    items: list[str | None] = [link.item for link in links]

    def from_source(k: int) -> str | None:
        src, dst = nodes[links[k].source], nodes[links[k].target]
        if src.type == "depot_out":
            return src.item
        if src.type == "machine":
            made = {q.item for q in recipes[src.id].outputs if q.qty > 0}
            if len(made) == 1:
                return next(iter(made))
            if dst.type == "machine":
                wanted = made & {q.item for q in recipes[dst.id].inputs}
                if len(wanted) == 1:
                    return next(iter(wanted))
            return None
        if src.type in LOGISTICS:  # passes on whatever comes in
            arriving = {items[j] for j, l in enumerate(links) if l.target == src.id and items[j]}
            return next(iter(arriving)) if len(arriving) == 1 else None
        return None

    changed = True
    while changed:
        changed = False
        for k in range(len(links)):
            if items[k] is None:
                found = from_source(k)
                if found:
                    items[k], changed = found, True
    for k, link in enumerate(links):  # nothing feeds it, but it ends at a machine that takes one item only
        if items[k] is None and nodes[link.source].type in LOGISTICS and nodes[link.target].type == "machine":
            used = {q.item for q in recipes[link.target].inputs}
            if len(used) == 1:
                items[k] = next(iter(used))
    for k, item in enumerate(items):
        if item is None and "machine" in (nodes[links[k].source].type, nodes[links[k].target].type):
            problems.append(f"link {link_ids[k]}: cannot tell which item it carries, set `item`")
    return items
