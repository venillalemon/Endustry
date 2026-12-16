import json
from pathlib import Path

import pytest

from ark_game import LayoutError, compile_layout, evaluate_layout, load_pack
from ark_game.layout import Layout

PACK = load_pack("endfield-1.7")
EXAMPLES = Path(__file__).resolve().parents[1] / "examples"

ORE, NUGGET, PART, BOTTLE = "item_iron_ore", "item_iron_nugget", "item_iron_cmpt", "item_iron_bottle"
FURNACE, FITTING, SHAPER = "furnance_iron_nugget_1", "component_iron_cmpt_1", "shaper_iron_bottle_1"


def layout(nodes, links):
    return {
        "game": PACK.id,
        "nodes": nodes,
        "links": [{"source": s, "target": t, **(extra[0] if extra else {})} for s, t, *extra in links],
    }


def machine(id, recipe, **kw):
    return {"id": id, "type": "machine", "recipe": recipe, **kw}


def by_id(items):
    return {x.id: x for x in items}


def test_pack_has_ports_and_defaults():
    assert PACK.machine("item_port_grinder_1").ports.belt_in == 3
    assert PACK.machine("item_port_power_sta_1").ports.belt_in == 2
    assert PACK.defaults["depot_port_rate"] == 30
    assert PACK.transport == {"solid": 30, "liquid": 120, "gas": 120}


# ------------------------------------------------------------------ compiling


def test_pack_has_the_waste_treatment_unit():
    pack = load_pack("endfield-1.7")
    unit = pack.machine("item_port_liquid_cleaner_1")
    assert unit.name["zh"] == "废料处理机" and unit.power_w == 50 and unit.ports.pipe_in == 1
    takes = {r.inputs[0].item: 60 / r.time_s * r.inputs[0].qty for r in pack.recipes if r.machine == unit.id}
    assert takes == {"item_liquid_sewage": 30, "item_liquid_xiranite_poly": 30,
                     "item_liquid_xiranite_lowpoly": 30, "item_gas_copper_bright_turbid": 30}


def test_single_links_connect_cores_directly():
    c = compile_layout(Layout.model_validate(layout(
        [{"id": "ore", "type": "depot_out", "item": ORE}, machine("f", FURNACE), {"id": "out", "type": "depot_in"}],
        [("ore", "f"), ("f", "out")],
    )), PACK)
    # recipe quantities sit on the cores, as ports named after the item; edges only connect
    assert c.graph["nodes"] == [
        {"id": "ore", "kind": "core", "rate": 30, "inputs": {}, "outputs": {"out": 1}},
        {"id": "f", "kind": "core", "rate": 30, "inputs": {ORE: 1}, "outputs": {NUGGET: 1}},
        {"id": "out", "kind": "core", "rate": 30, "inputs": {"in": 1}, "outputs": {}},
    ]
    assert c.graph["edges"] == [
        {"id": "l0", "source": "ore", "target": "f", "cap": 30, "source_port": "out", "target_port": ORE},
        {"id": "l1", "source": "f", "target": "out", "cap": 30, "source_port": NUGGET, "target_port": "in"},
    ]
    assert c.edge_item == {"l0": ORE, "l1": NUGGET}


def test_several_links_of_one_item_get_a_merge_or_split():
    # the shaper eats 60 nuggets/min: two belts in; a planter makes 60 grass/min: two belts out
    c = compile_layout(Layout.model_validate(layout(
        [
            {"id": "a", "type": "depot_out", "item": NUGGET}, {"id": "b", "type": "depot_out", "item": NUGGET},
            machine("shaper", SHAPER), {"id": "out", "type": "depot_in"},
        ],
        [("a", "shaper"), ("b", "shaper"), ("shaper", "out")],
    )), PACK)
    nodes = {n["id"]: n for n in c.graph["nodes"]}
    edges = {e["id"]: e for e in c.graph["edges"]}
    extra = f"shaper/in/{NUGGET}"
    assert nodes[extra] == {"id": extra, "kind": "merge"}
    assert nodes["shaper"]["inputs"] == {NUGGET: 2} and nodes["shaper"]["outputs"] == {BOTTLE: 1}
    # two belts merge here, so the edge into the machine carries at most what the two can bring
    assert edges[extra] == {"id": extra, "source": extra, "target": "shaper", "cap": 60, "target_port": NUGGET}
    assert edges["l0"] == {"id": "l0", "source": "a", "target": extra, "cap": 30, "source_port": "out"}
    assert edges["l2"]["source_port"] == BOTTLE


def test_item_is_inferred_through_logistics_and_for_multi_output_machines():
    dismantle = next(r for r in PACK.recipes if r.machine == "item_port_dismantler_1" and len(r.outputs) == 2)
    full, (empty, liquid) = dismantle.inputs[0].item, [q.item for q in dismantle.outputs]
    refill = next(r for r in PACK.recipes if r.machine == "item_port_filling_pd_mc_1"
                  and {q.item for q in r.inputs} == {empty, liquid})
    c = compile_layout(Layout.model_validate(layout(
        [
            {"id": "src", "type": "depot_out", "item": full}, machine("dis", dismantle.id),
            machine("fill", refill.id), {"id": "sp", "type": "splitter"},
            {"id": "out", "type": "depot_in"}, {"id": "out2", "type": "depot_in"},
        ],
        # dis -> fill twice: one link must be the bottle, the other the liquid, so both need `item`
        [("src", "dis"), ("dis", "fill", {"item": empty}), ("dis", "fill", {"item": liquid}),
         ("fill", "sp"), ("sp", "out"), ("sp", "out2")],
    )), PACK)
    assert c.edge_item["l3"] == c.edge_item["l4"] == c.edge_item["l5"] == full
    caps = {e["id"]: e["cap"] for e in c.graph["edges"]}
    assert caps["l1"] == 30 and caps["l2"] == 120  # bottle on a belt, liquid in a pipe


@pytest.mark.parametrize(
    "nodes, links, expected",
    [
        ([{"id": "x", "type": "depot_out", "item": PART}, machine("f", FURNACE), {"id": "out", "type": "depot_in"}],
         [("x", "f"), ("f", "out")], "does not use"),
        ([{"id": f"ore{k}", "type": "depot_out", "item": ORE} for k in range(2)] + [{"id": "sp", "type": "splitter"}],
         [("ore0", "sp"), ("ore1", "sp")], "a splitter takes at most 1 in and 3 out, has 2 in and 0 out"),
        ([machine("pump", "pump:pump_1:item_liquid_water"), {"id": "out", "type": "depot_in"}], [("pump", "out")],
         "cannot enter the depot"),
        ([machine("f", "no_such_recipe")], [], "unknown recipe"),
        ([machine("dis", "dismantler_iron_water_1"), {"id": "sp", "type": "splitter"}], [("dis", "sp")],
         "cannot tell which item"),
    ],
)
def test_impossible_layouts_are_explained(nodes, links, expected):
    with pytest.raises(LayoutError, match=expected):
        evaluate_layout(layout(nodes, links))


def test_port_count_is_checked():
    nodes = [{"id": f"s{k}", "type": "depot_out", "item": ORE} for k in range(4)]
    nodes += [machine("f", FURNACE), {"id": "out", "type": "depot_in"}]
    links = [(f"s{k}", "f") for k in range(4)] + [("f", "out")]
    with pytest.raises(LayoutError, match="uses 4 belt in ports, item_port_furnance_1 has 3"):
        evaluate_layout(layout(nodes, links))


# ------------------------------------------------------------------ evaluating


def test_parts_and_bottles_example():
    rep = evaluate_layout(json.loads((EXAMPLES / "parts_and_bottles.json").read_text()))
    nodes, links = by_id(rep.nodes), by_id(rep.links)
    assert rep.unique is True
    assert rep.depot == pytest.approx({BOTTLE: 7.5, PART: 15, ORE: -30})
    assert nodes["furnace"].utilization == pytest.approx(1)
    assert nodes["shaper"].utilization == pytest.approx(0.25)
    assert links["l1"].flow == pytest.approx(30) and links["l1"].cap == 30
    assert rep.power.demand_w == 5 + 20 + 10 and rep.power.ok


def wiring(three_way: bool):
    nodes = [
        {"id": "nug", "type": "depot_out", "item": NUGGET}, {"id": "sp", "type": "splitter"},
        machine("fit", FITTING), machine("shape", SHAPER),
        {"id": "parts", "type": "depot_in"}, {"id": "bottles", "type": "depot_in"},
    ]
    links = [("nug", "sp"), ("sp", "fit"), ("sp", "shape"), ("fit", "parts"), ("shape", "bottles")]
    if three_way:
        links.append(("sp", "shape"))
    return evaluate_layout(layout(nodes, links)).depot


def test_same_machines_different_wiring():
    assert wiring(False) == pytest.approx({BOTTLE: 7.5, PART: 15, NUGGET: -30})
    assert wiring(True) == pytest.approx({BOTTLE: 10, PART: 10, NUGGET: -30})


def test_limiter_slows_the_machine_before_it():
    rep = evaluate_layout(layout(
        [{"id": "ore", "type": "depot_out", "item": ORE}, machine("f", FURNACE),
         {"id": "valve", "type": "limiter", "rate": 12}, {"id": "out", "type": "depot_in"}],
        [("ore", "f"), ("f", "valve"), ("valve", "out")],
    ))
    nodes = by_id(rep.nodes)
    assert nodes["f"].utilization == pytest.approx(0.4)
    assert nodes["valve"].utilization == pytest.approx(1)
    assert rep.depot[NUGGET] == pytest.approx(12)


def test_low_purity_miner_runs_at_half_speed():
    rep = evaluate_layout(layout(
        [machine("mine", "mine:miner_3:item_iron_ore", speed=0.5), {"id": "out", "type": "depot_in"}],
        [("mine", "out")],
    ))
    assert rep.depot == pytest.approx({ORE: 10})


def test_seed_loop_example_needs_priming():
    rep = evaluate_layout(json.loads((EXAMPLES / "seed_loop.json").read_text()))
    nodes = by_id(rep.nodes)
    assert rep.unique is False
    assert rep.depot == pytest.approx({"item_plant_grass_1": 30})
    assert rep.lower.depot == pytest.approx({"item_plant_grass_1": 0})
    stalled = by_id(rep.lower.nodes)
    assert stalled["planter"].rate == 0 and stalled["pump"].utilization == 0
    assert nodes["planter"].utilization == pytest.approx(1)
    assert nodes["pump"].utilization == pytest.approx(0.5)


def test_thermal_bank_power():
    battery = "item_proc_battery_3"
    rep = evaluate_layout(layout(
        [{"id": "b", "type": "depot_out", "item": battery},
         machine("bank", "thermal_bank_item_proc_battery_3_1")],
        [("b", "bank")],
    ))
    assert rep.depot == pytest.approx({battery: -1.5})
    assert rep.power.generated_w == pytest.approx(1100) and rep.power.ok


def test_soft_drink_example():
    """A whole line: iron parts + filled bottles -> soft drinks. The grass side is over-built
    and gets throttled back by the bottle supply; checked by hand."""
    rep = evaluate_layout(json.loads((EXAMPLES / "soft_drink.json").read_text()))
    nodes, links = by_id(rep.nodes), by_id(rep.links)
    assert rep.depot == pytest.approx({"item_bottled_food_4": 3, ORE: -60})
    runs = {n.id: n.rate for n in rep.nodes if n.type == "machine"}
    assert runs == pytest.approx({
        "furnace1": 30, "furnace2": 30, "fitting": 30, "shaper": 15,
        "pump1": 7.5, "pump2": 15, "planter": 7.5, "collector": 7.5, "grinder": 7.5, "pool": 15,
        "filler": 15, "packer": 3,
    })
    assert nodes["packer"].utilization == pytest.approx(0.5)
    assert links["powder"].flow == pytest.approx(15) and links["solution"].cap == 120
    assert rep.unique is False  # the seed loop: an empty planter never starts
    assert rep.lower.depot == pytest.approx({"item_bottled_food_4": 0, ORE: 0})
    assert {n.utilization for n in rep.lower.nodes if n.type == "depot_out"} == {0}
    assert rep.power.demand_w == 185 and rep.power.ok


def test_enriched_copper_component_example():
    """Four ore -> furnace -> grinder -> pool chains feed one purifier, whose acid returns to chain 1."""
    rep = evaluate_layout(json.loads((EXAMPLES / "enriched_copper_component.json").read_text()))
    nodes = by_id(rep.nodes)
    assert rep.depot == pytest.approx({
        "item_copper_ore": -120, "item_iron_powder": -15, "item_xiranite_enr_powder": -3, "item_equip_script_4_2": 1.5,
    })
    assert nodes["purifier"].utilization == pytest.approx(1)
    assert nodes["enrpool"].utilization == pytest.approx(0.5)
    assert nodes["winder"].utilization == pytest.approx(0.25)
    assert rep.unique is False  # the acid return loop can also sit jammed


def test_enriched_copper_component_full_example():
    """Two of the lines above side by side, eight chains in all; each purifier's acid goes to the
    other side's first chain, and both feed one enriched-copper pool, which then runs full."""
    rep = evaluate_layout(json.loads((EXAMPLES / "enriched_copper_component_full.json").read_text()))
    nodes = by_id(rep.nodes)
    assert rep.depot == pytest.approx({
        "item_copper_ore": -240, "item_iron_powder": -30, "item_xiranite_enr_powder": -6, "item_equip_script_4_2": 3,
    })
    assert [nodes[n].utilization for n in ("purifierA", "purifierB", "enrpool", "fitting")] == pytest.approx([1] * 4)
    assert nodes["winder"].utilization == pytest.approx(0.5)  # the component maker itself is still half idle
    assert rep.unique is False and rep.lower.depot == pytest.approx({k: 0 for k in rep.depot})


def test_enriched_copper_component_sewage_reuse_example():
    """The enriched-copper pool's two products meet again in the component maker: the nuggets through
    the fitting unit, the sewage through the waste pool and the oven. No directed cycle and no splitter
    or converger on the undirected one, and both branches need ten pool runs per component."""
    rep = evaluate_layout(json.loads((EXAMPLES / "enriched_copper_component_sewage_reuse.json").read_text()))
    nodes = by_id(rep.nodes)
    assert rep.depot == pytest.approx({
        "item_iron_powder": -30, "item_xiranite_powder": -60, "item_copper_bottle": -30,
        "item_fbottle_copper_xiranite_lowpoly": 30, "item_equip_script_4_2": 3,
    })
    assert [nodes[n].utilization for n in ("hetonite_pool", "fitting", "waste_pool", "oven")] == pytest.approx([1] * 4)
    assert nodes["gearing"].utilization == pytest.approx(0.5)
    # the pool waiting for both products to leave while the component maker waits for both to arrive
    assert rep.unique is False and rep.lower.depot == pytest.approx({k: 0 for k in rep.depot})


def test_sewage_bottling_jam_example():
    """The same shape with ratios that do not match: the furnace makes one nugget and one sewage per
    run, a bottle takes two nuggets and holds one sewage. The spare sewage has nowhere to go, so the
    only steady state is the stopped line."""
    rep = evaluate_layout(json.loads((EXAMPLES / "sewage_bottling_jam.json").read_text()))
    nodes = by_id(rep.nodes)
    assert rep.unique is True
    assert [link.flow for link in rep.links] == pytest.approx([0] * 6)
    assert [nodes[n].utilization for n in ("ore", "pump", "furnace", "shaper", "filler", "store")] == pytest.approx([0] * 6)


def test_liquid_heavy_xiranite_example():
    """Liquid heavy xiranite from natural resources only: copper ore, water, acid, and two kinds of field.
    One heavy oven sets the pace, 6 per minute, bottled in bottles shaped from the line's own nuggets.
    Six columns turn grass and sandleaf into stabilized carbon for three xiranite ovens: two feed the heavy
    oven, the third feeds the pool that liquefies xiranite. The effluent comes from the waste pool (24) and
    from purifying that pool's inert effluent (6); the purifier's water runs a second furnace."""
    rep = evaluate_layout(json.loads((EXAMPLES / "liquid_heavy_xiranite.json").read_text()))
    nodes, links = by_id(rep.nodes), by_id(rep.links)
    # nothing but ore is drawn from the depot
    assert rep.depot == pytest.approx({
        "item_copper_ore": -30, "item_copper_nugget": 18, "item_fbottle_copper_xiranite_enr": 6,
    })
    assert [nodes[n].utilization for n in ("heavy_oven", "xiranite_oven1", "xiranite_oven2")] == pytest.approx([1] * 3)
    # the third xiranite oven and everything behind it follow the waste pool
    follow = ("xiranite_oven3", "stable_furnace5", "stable_furnace6", "grass_planter3", "xiranite_pool", "waste_pool", "furnace")
    assert [nodes[n].utilization for n in follow] == pytest.approx([0.8] * len(follow))
    assert nodes["sand_grinder2"].utilization == pytest.approx(26 / 30)
    tail = ("purifier", "reclaim_furnace", "heavy_pool", "shaper", "filler")
    assert [nodes[n].utilization for n in tail] == pytest.approx([0.2] * len(tail))
    assert [links[k].flow for k in ("waste", "waste_reclaimed", "waste_to_oven")] == pytest.approx([24, 6, 30])
    assert links["liquid_heavy_xiranite"].flow == pytest.approx(6)
    # the fields need seeds to start
    assert rep.unique is False and rep.lower.depot == pytest.approx({k: 0 for k in rep.depot})


def test_wuling_drink_battery_example():
    """Premium grass soft drinks and mid-capacity Wuling batteries on one line, sized on four
    ovens; two thermal banks burning the line's own batteries cover its power."""
    rep = evaluate_layout(json.loads((EXAMPLES / "wuling_drink_battery.json").read_text()))
    nodes = by_id(rep.nodes)
    assert rep.depot == pytest.approx({
        "item_bottled_food_5": 24, "item_proc_battery_5": 12,
        "item_copper_ore": -480, "item_originium_ore": -600, "item_iron_ore": -75,
    })
    assert [nodes[f"thermal_bank{k}"].utilization for k in (1, 2)] == pytest.approx([1, 1]) and rep.power.ok
    assert rep.power.generated_w == pytest.approx(6400) and rep.power.demand_w == pytest.approx(4070)
    # 150 waste a minute is two and a half crystal pools: the third chain runs at half speed
    below = sorted(n.id for n in rep.nodes if n.type == "machine" and n.utilization < 1 - 1e-6)
    assert below == ["battery_packer3", "crystal_pool3", "drain15", "iron_furnace3", "iron_grinder3", "water_copper8"]
    assert all(nodes[i].utilization == pytest.approx(0.5) for i in below)


def test_wuling_drink_battery_gas_example():
    """The same line with the ovens in a stable environment: xiranite from plain carbon. The
    output is the same; the stabilized carbon chains and most of the sand leaf farm are gone."""
    rep = evaluate_layout(json.loads((EXAMPLES / "wuling_drink_battery_gas.json").read_text()))
    nodes = by_id(rep.nodes)
    assert rep.depot == pytest.approx({
        "item_bottled_food_5": 24, "item_proc_battery_5": 13.5,
        "item_copper_ore": -480, "item_originium_ore": -600, "item_iron_ore": -75,
    })
    assert rep.power.ok and rep.power.demand_w == pytest.approx(3400)
    assert all(nodes[f"oven{k}"].utilization == pytest.approx(1) for k in range(1, 5))
    # the dispersing unit takes 6 of the extractor's 20 inergen a minute
    assert nodes["disperser"].utilization == pytest.approx(1) and nodes["gas_pump"].utilization == pytest.approx(0.3)


def test_split_ratio_4_1_example():
    rep = evaluate_layout(json.loads((EXAMPLES / "split_ratio_4_1.json").read_text()))
    links = by_id(rep.links)
    assert rep.unique is True
    # links in file order: in-m0, m0-s1, s1-m1 twice, s1-s2, m1-out4, s2-out1, s2-m0
    assert [links[f"l{k}"].flow for k in range(8)] == pytest.approx([25, 30, 10, 10, 10, 20, 5, 5])


# The corner_* examples: (example, unique, depot balance, depot balance of the lowest state).
CORNERS = [
    ("corner_closed_loop_makeup_jam", True, {}, None),
    ("corner_complete_k4_ring_bus", True, {"item_iron_nugget": 52.8, "item_iron_ore": -52.8}, None),
    # supply and demand are 10 at every station: how much ore keeps going round is free, the products are not
    ("corner_k4_ring_bus_free_circulation", False, {"item_iron_nugget": 40, "item_iron_ore": -40},
     {"item_iron_nugget": 40, "item_iron_ore": -40}),
    ("corner_converger_chain_unfair_shares", True,
     {"item_glass_bottle": 3.75, "item_glass_cmpt": 18.75, "item_quartz_powder": 3.75}, None),
    ("corner_dense_bipartite_k33", True,
     {"item_fbottle_iron_water": 15.5, "item_iron_cmpt": 30, "item_iron_ore": -60, "item_iron_powder": 9}, None),
    ("corner_diamond_rebalances_through_splitter", True,
     {"item_bottled_food_4": 1.5, "item_iron_ore": -30, "item_plant_grass_1": -3.75}, None),
    ("corner_forest_two_pass", True,
     {"item_fbottle_iron_water": 4, "item_glass_bottle": 10 / 3, "item_glass_cmpt": 20 / 3, "item_iron_cmpt": 11,
      "item_iron_enr_cmpt": 5.5, "item_plant_moss_3": -11 / 6, "item_quartz_glass": 20 / 3}, None),
    ("corner_loop_return_over_half_jams", True, {"item_copper_nugget": 30, "item_copper_ore": -30}, None),
    # a stopped ring: the flows (all 0) are the only ones, but the offers or the accepts on the ring are not
    ("corner_same_flow_two_accepts", True, {}, None),
    ("corner_same_flow_two_offers", True, {}, None),
    # the largest total flow is reached by three flow patterns (15/15, 30/0, 0/30); the depot balance is the same in all
    ("corner_same_total_three_flows", False, {"item_plant_grass_1": 30}, {}),
    ("corner_nested_feedback_ratio_splitter", True,
     {"item_iron_bottle": 1.5, "item_iron_cmpt": 10, "item_iron_nugget": -25, "item_iron_powder": 12}, None),
    ("corner_two_loops_share_edge", False,
     {"item_fbottle_iron_grass_1": 20, "item_iron_bottle": -20, "item_plant_grass_1": 10}, {}),
    ("corner_two_loops_share_node", False,
     {"item_copper_nugget": 30, "item_copper_ore": -30, "item_iron_powder": -150 / 11, "item_xiranite_poly": 150 / 11,
      "item_xiranite_powder": -240 / 11},
     {"item_copper_nugget": 30, "item_copper_ore": -30}),
]


def moving(depot):
    return {item: v for item, v in depot.items() if abs(v) > 1e-9}


@pytest.mark.parametrize("name, unique, depot, lowest", CORNERS)
def test_corner_examples(name, unique, depot, lowest):
    rep = evaluate_layout(json.loads((EXAMPLES / f"{name}.json").read_text()))
    assert rep.unique is unique
    assert moving(rep.depot) == pytest.approx(depot, abs=1e-5)
    assert (rep.lower is None) == (lowest is None)
    if rep.lower:
        assert moving(rep.lower.depot) == pytest.approx(lowest, abs=1e-5)


def test_free_circulation_between_four_stations():
    rep = evaluate_layout(json.loads((EXAMPLES / "corner_k4_ring_bus_free_circulation.json").read_text()))
    # each station passes on c = 10 to 20 per minute: at most what its belt of 30 leaves beside the
    # supply of 10, at least as much as its furnace gets from the splitter
    between = lambda state: sum(l.flow for l in state.links if l.source.startswith("to_others"))
    assert between(rep) == pytest.approx(4 * 20) and between(rep.lower) == pytest.approx(4 * 10)


def test_every_corner_example_is_listed():
    assert sorted(p.stem for p in EXAMPLES.glob("corner_*.json")) == sorted(c[0] for c in CORNERS)


# ------------------------------------------------------------------ nothing connected

def test_input_nothing_supplies_is_offered_nothing():
    rep = evaluate_layout(layout([machine("f", FURNACE), {"id": "out", "type": "depot_in"}], [("f", "out")]))
    assert rep.unique is True and rep.links[0].flow == 0
    f = next(n for n in rep.nodes if n.id == "f")
    assert f.utilization == 0


def test_product_with_nowhere_to_go_stops_the_machine():
    rep = evaluate_layout(layout([{"id": "ore", "type": "depot_out", "item": ORE}, machine("f", FURNACE)], [("ore", "f")]))
    assert rep.links[0].flow == 0 and rep.links[0].offer == 30 and rep.links[0].accept == 0
    f = next(n for n in rep.nodes if n.id == "f")
    assert f.utilization == 0


def test_open_splitter_outlet_takes_nothing():
    nodes = [{"id": "ore", "type": "depot_out", "item": ORE}, {"id": "sp", "type": "splitter"},
             {"id": "sp2", "type": "splitter"}, {"id": "out", "type": "depot_in"}]
    rep = evaluate_layout(layout(nodes, [("ore", "sp"), ("sp", "out"), ("sp", "sp2")]))  # sp2 leads nowhere
    assert [l.flow for l in rep.links] == [30, 30, 0]


def test_open_converger_inlet_brings_nothing():
    nodes = [{"id": "ore", "type": "depot_out", "item": ORE}, {"id": "cv", "type": "converger"},
             {"id": "cv2", "type": "converger"}, {"id": "out", "type": "depot_in"}]
    rep = evaluate_layout(layout(nodes, [("ore", "cv"), ("cv2", "cv"), ("cv", "out")]))  # nothing enters cv2
    assert [l.flow for l in rep.links] == [30, 0, 30]
    assert rep.links[1].item is None


def test_unfed_splitter_into_a_machine():
    nodes = [{"id": "sp", "type": "splitter"}, machine("f", FURNACE), {"id": "out", "type": "depot_in"}]
    rep = evaluate_layout(layout(nodes, [("sp", "f"), ("f", "out")]))
    assert [(l.item, l.flow) for l in rep.links] == [(ORE, 0), (NUGGET, 0)]


def test_facilities_with_no_link_at_all():
    nodes = [machine("f", FURNACE), {"id": "ore", "type": "depot_out", "item": ORE}, {"id": "out", "type": "depot_in"},
             {"id": "sp", "type": "splitter"}, {"id": "cv", "type": "converger"}, {"id": "lim", "type": "limiter", "rate": 5}]
    rep = evaluate_layout(layout(nodes, []))
    assert rep.unique is True and rep.links == [] and not any(rep.depot.values())
    assert all(n.utilization == 0 for n in rep.nodes if n.utilization is not None)


def test_ring_nothing_feeds_has_no_item():
    nodes = [{"id": "sp", "type": "splitter"}, {"id": "cv", "type": "converger"}]
    rep = evaluate_layout(layout(nodes, [("sp", "cv"), ("cv", "sp")]))
    assert [l.item for l in rep.links] == [None, None] and rep.depot == {}


def test_ring_of_splits_and_merges_is_proven_fast():
    """K4 with every limiter at 30: without conservation rows at splits and merges the MILP needs ~15 s."""
    raw = json.loads((EXAMPLES / "corner_complete_k4_ring_bus.json").read_text())
    for n in raw["nodes"]:
        if n["type"] == "limiter":
            n["rate"] = 30
    rep = evaluate_layout(raw, options={"time_limit_s": 3})
    assert rep.unique is True and rep.warnings == []
    assert moving(rep.depot) == pytest.approx({"item_iron_nugget": 60, "item_iron_ore": -60}, abs=1e-5)
