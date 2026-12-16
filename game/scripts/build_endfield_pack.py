"""Build a game pack (data/<id>.json) from the datamined tables of Arknights: Endfield.

Nothing else reads the game's own formats: ark_game only reads the pack this script writes.
When the game updates, bump VERSION and TABLES_REF below and re-run:

    uv run python scripts/build_endfield_pack.py

The only source is https://github.com/rmxlinux/EndfieldData, folder TableCfg. The tables are
downloaded to data/.cache/ (not in git) on the first run:
- recipes             FactoryMachineCraftTable, FactoryMachineCraftGroupTable (length of a round)
- sources             FactoryMinerTable, FactoryFluidPumpInTable, FactoryGasMinerTable
- sinks               FactoryFluidConsumeTable (waste treatment unit), FactorySewageTreatImportTable
                      (sewage inlet of the water purification node), FactoryFuelItemTable (thermal
                      bank), FactoryVaporizerTable (gas dispersing unit)
- power, ports        FactoryBuildingTable, FactoryBuildingItemReverseTable (building -> its item)
- items, names        ItemTable, FactoryItemTable, I18nTextTable_{CN,EN,JP}
- hub, belt, pipe     FactoryHubTable, FactoryGridBeltTable, FactoryLiquidPipeTable

A source is a machine whose recipe has no inputs, a sink one whose recipe has no outputs.
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from functools import cache
from pathlib import Path

VERSION = "1.7"
TABLES_REPO = "rmxlinux/EndfieldData"
TABLES_REF = "3ac2c39c0b9ceafd6d8d656b34b0ba62b988195b"

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / ".cache"

LANGUAGES = {"zh": "CN", "en": "EN", "ja": "JP"}
ENV = {1: "stable", 2: "humid", 3: "acidic", 4: "xiranite"}  # gasEnv / genEnv
CATEGORY = {  # showingType of an item
    1: "natural_resource", 2: "natural_resource", 4: "industrial_product",
    5: "consumable_item", 15: "collection_material",
}
# The craft table lists what happens to an item inside a formation under the balancer;
# the machine that makes the formation is the spawner.
FORMATION_MACHINE = "magic_spawner_1"


class Tables:
    def __init__(self, ref: str) -> None:
        self.ref = ref

    @cache
    def __call__(self, name: str) -> dict:
        path = f"TableCfg/{name}.json"
        target = CACHE / TABLES_REPO.replace("/", "__") / self.ref / path
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            url = f"https://raw.githubusercontent.com/{TABLES_REPO}/{self.ref}/{path}"
            with urllib.request.urlopen(url, timeout=180) as resp:
                target.write_bytes(resp.read())
        return json.loads(target.read_text(encoding="utf-8"))

    def names(self, text: dict) -> dict[str, str]:
        return {lang: self(f"I18nTextTable_{code}")[str(text["id"])] for lang, code in LANGUAGES.items()}


def recipe(rid: str, building: str, time_s: float, inputs: dict[str, float], outputs: dict[str, float],
           tags: list[str] | None = None, power_out_w: float = 0.0, notes: str | None = None) -> dict:
    out = {
        "id": rid, "machine": building, "time_s": float(time_s),
        "inputs": [{"item": i, "qty": float(q)} for i, q in inputs.items()],
        "outputs": [{"item": i, "qty": float(q)} for i, q in outputs.items()],
        "power_out_w": float(power_out_w), "tags": tags or [],
    }
    if notes:
        out["notes"] = notes
    return out


def craft_recipes(t: Tables) -> list[dict]:
    items, groups = t("ItemTable"), t("FactoryMachineCraftGroupTable")
    out = []
    for rid, c in t("FactoryMachineCraftTable").items():
        inputs = {q["id"]: q["count"] for g in c["ingredients"] for q in g["group"]}
        outputs = {q["id"]: q["count"] for g in c["outcomes"] for q in g["group"]}
        tags, notes = [], None
        if any("item_obtain_activity_formula" in items[i]["noObtainWayId"] for i in outputs):
            tags.append("event")
        if c["gasEnv"]:
            tags += ["needs_env", f"env:{ENV[c['gasEnv']]}"]
        if c["byproduct"]["id"]:
            # Each craft yields either the main output or the byproduct.
            p = c["byproduct"]["prob"] / 100.0
            outputs = {i: q * (1 - p) for i, q in outputs.items()}
            outputs[c["byproduct"]["id"]] = c["byproduct"]["count"] * p
            tags.append("random")
            notes = "outputs are expected values of a random recipe; needs buffering in layout"
        building = FORMATION_MACHINE if rid.startswith("formation_") else c["machineId"]
        seconds = c["progressRound"] * groups[c["formulaGroupId"]]["msPerRound"] / 1000.0
        out.append(recipe(rid, building, seconds, inputs, outputs, tags, notes=notes))
    return out


def sink_recipes(t: Tables) -> list[dict]:
    out = []
    for table in ("FactoryFluidConsumeTable", "FactorySewageTreatImportTable"):
        for bid, m in t(table).items():
            for fluid in m["liquidable"]:
                out.append(recipe(f"{bid}_{fluid}_1", bid, m["msPerRound"] / 1000.0, {fluid: 1}, {},
                                  notes="volume per round assumed 1 (not in table)"))
    for bid, m in t("FactoryPowerStationTable").items():
        for fuel, f in t("FactoryFuelItemTable").items():
            out.append(recipe(f"thermal_bank_{fuel}_1", bid, f["progressRound"] * m["msPerRound"] / 1000.0,
                              {fuel: 1}, {}, ["generator"], power_out_w=f["powerProvide"]))
    for bid, m in t("FactoryVaporizerTable").items():
        for g in m["groups"]:  # consumeRate is a minute: endfield.wiki.gg/wiki/Gas_Dispersing_Unit
            env = ENV[g["genEnv"]]
            out.append(recipe(f"vaporizer_{env}_env_1", bid, 60, {g["consumeItem"]: g["consumeRate"]}, {},
                              ["env_source", f"provides_env:{env}"]))
    return out


def source_recipes(t: Tables) -> list[dict]:
    out = []
    for table, prefix, note in (
        ("FactoryMinerTable", "mine", "stands on an ore node of that ore"),
        ("FactoryGasMinerTable", "gas", "stands on a gas vent of that gas"),
    ):
        for bid, m in t(table).items():
            for e in m["mineable"]:
                uses = e["consumeItem"]
                out.append(recipe(f"{prefix}:{bid}:{e['miningItemId']}", bid, m["msPerRound"] / 1000.0,
                                  {uses["id"]: uses["count"]} if uses["id"] else {},
                                  {e["miningItemId"]: e["produceRate"]}, ["extractor"], notes=note))
    for bid, m in t("FactoryFluidPumpInTable").items():
        for fluid in m["enableLiquidIds"]:
            out.append(recipe(f"pump:{bid}:{fluid}", bid, m["msPerRound"] / 1000.0, {}, {fluid: 1}, ["extractor"],
                              notes="volume per round assumed 1 (not in table); needs a matching source"))
    return out


def port_counts(building: dict) -> dict:
    counts = {"belt_in": 0, "belt_out": 0, "pipe_in": 0, "pipe_out": 0}
    for side, ports in (("in", building["inputPorts"]), ("out", building["outputPorts"])):
        for port in ports:
            counts[f"{'pipe' if port.get('isPipe') else 'belt'}_{side}"] += 1
    return counts


def machine_kind(recipes: list[dict]) -> str:
    if any("extractor" in r["tags"] for r in recipes):
        return "extractor"
    if any("generator" in r["tags"] for r in recipes):
        return "power"
    return "utility" if all(not r["outputs"] for r in recipes) else "production"


def item_names(t: Tables, item_ids: list[str]) -> dict[str, dict]:
    """The game calls every filled bottle by the bottle's name; add what is in it."""
    items, phase = t("ItemTable"), t("FactoryItemTable")
    names = {i: t.names(items[i]["name"]) for i in item_ids}
    out = dict(names)
    for c in t("FactoryMachineCraftTable").values():
        if c["machineId"] != "filling_powder_mc_1":
            continue
        fluids = [q["id"] for g in c["ingredients"] for q in g["group"] if phase[q["id"]]["phaseType"] != 1]
        filled = c["outcomes"][0]["group"][0]["id"]
        if fluids and filled.startswith(("item_fbottle_", "item_gasjar_")):
            out[filled] = {
                lang: f"{name} ({names[fluids[0]][lang]})" if lang == "en" else f"{name}（{names[fluids[0]][lang]}）"
                for lang, name in names[filled].items()
            }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tables-ref", default=TABLES_REF)
    args = ap.parse_args()
    t = Tables(args.tables_ref)
    buildings, building_items = t("FactoryBuildingTable"), t("FactoryBuildingItemReverseTable")
    all_items, factory_items = t("ItemTable"), t("FactoryItemTable")

    crafted = sorted(craft_recipes(t) + sink_recipes(t), key=lambda r: r["id"])
    sources = source_recipes(t)
    item_ids = sorted({q["item"] for r in crafted for q in r["inputs"] + r["outputs"]})
    sources = [r for r in sources if all(q["item"] in item_ids for q in r["inputs"] + r["outputs"])]
    recipes = crafted + sources

    names = item_names(t, item_ids)
    items = [{
        "id": i, "name": names[i],
        # solid travels on belts, the rest in pipes; phaseType 1 solid, 2 liquid, 4 gas
        "kind": "solid" if factory_items[i]["phaseType"] == 1 else "liquid",
        "raw": all_items[i]["showingType"] == 1, "tier": all_items[i]["rarity"],
        "category": CATEGORY.get(all_items[i]["showingType"]),
    } for i in item_ids]

    by_building: dict[str, list[dict]] = {}
    for r in recipes:
        by_building.setdefault(r["machine"], []).append(r)
    machine_id = {}
    for bid, rs in by_building.items():
        # a machine goes by the id of its item; miners and pumps, and what has no item, by the building's
        source = machine_kind(rs) == "extractor"
        machine_id[bid] = bid if source or bid not in building_items else building_items[bid]["itemId"]
    machines = [{
        "id": machine_id[bid], "name": t.names(buildings[bid]["name"]),
        "power_w": float(buildings[bid]["powerConsume"]), "kind": machine_kind(rs),
        "ports": port_counts(buildings[bid]),
    } for bid, rs in by_building.items()]
    machines.sort(key=lambda m: (m["kind"] == "extractor", m["id"]))
    for r in recipes:
        r["machine"] = machine_id[r["machine"]]

    belt_ms = next(iter(t("FactoryGridBeltTable").values()))["beltData"]["msPerRound"]
    pipe = next(iter(t("FactoryLiquidPipeTable").values()))["pipeData"]
    pack = {
        "id": f"endfield-{VERSION}",
        "game": "Arknights: Endfield",
        "version": VERSION,
        "sources": {TABLES_REPO: args.tables_ref},
        "defaults": {
            "base_power_w": float(t("FactoryHubTable")["sp_hub_1"]["powerGenerate"]),
            "depot_port_rate": 60000.0 / belt_ms,  # a depot port is one belt
        },
        "transport": {
            "solid": 60000.0 / belt_ms,
            "liquid": 60000.0 / pipe["msPerRound"] * pipe["volume"],
            "gas": 60000.0 / pipe["msPerRound"] * pipe["volume"],
        },
        "items": items,
        "machines": machines,
        "recipes": recipes,
    }
    out = ROOT / "data" / f"{pack['id']}.json"
    out.write_text(json.dumps(pack, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {out}: {len(items)} items, {len(machines)} machines, {len(recipes)} recipes")


if __name__ == "__main__":
    main()
