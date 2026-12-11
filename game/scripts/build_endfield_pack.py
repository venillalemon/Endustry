"""Build a game pack (data/<id>.json) from Arknights: Endfield datamined tables.

Nothing else reads the game's own formats: ark_game only reads the pack this script writes.
When the game updates, bump the refs below (or pass --recipes-ref / --tables-ref) and re-run:

    uv run python scripts/build_endfield_pack.py

Sources
- recipes/items/facilities: OoWJZZoO/endfield-recipes endfield_recipes.json (MIT), itself
  extracted from rmxlinux/EndfieldData TableCfg.
- extractors, ports, hub power, belt/pipe speed: rmxlinux/EndfieldData TableCfg directly.
- gas: gas extractors from FactoryGasMinerTable; what a gas dispersing unit takes from
  FactoryVaporizerTable (`consumeRate`, a minute: endfield.wiki.gg/wiki/Gas_Dispersing_Unit says
  6 units a minute make the environment; the recipes file has it as 6 a second).
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from pathlib import Path

RECIPES_REPO = "OoWJZZoO/endfield-recipes"
RECIPES_REF = "165138ebd0cfa35866cf6c99d82fa9f343bf5a18"
TABLES_REPO = "rmxlinux/EndfieldData"
TABLES_REF = "3ac2c39c0b9ceafd6d8d656b34b0ba62b988195b"

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / ".cache"


def fetch_json(repo: str, ref: str, path: str) -> dict:
    target = CACHE / repo.replace("/", "__") / ref / path
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://raw.githubusercontent.com/{repo}/{ref}/{path}"
        with urllib.request.urlopen(url, timeout=60) as resp:
            target.write_bytes(resp.read())
    return json.loads(target.read_text(encoding="utf-8"))


# Facilities whose building id cannot be derived from their recipes.
BUILDING_OF = {"item_port_power_sta_1": "power_station_1"}


def port_counts(building: dict) -> dict:
    counts = {"belt_in": 0, "belt_out": 0, "pipe_in": 0, "pipe_out": 0}
    for port in building["inputPorts"]:
        counts["pipe_in" if port.get("isPipe") else "belt_in"] += 1
    for port in building["outputPorts"]:
        counts["pipe_out" if port.get("isPipe") else "belt_out"] += 1
    return counts


def building_id(machine_id: str, recipes: list[dict], craft: dict, buildings: dict) -> str | None:
    stripped = machine_id.removeprefix("item_port_")
    if machine_id in BUILDING_OF:
        return BUILDING_OF[machine_id]
    if stripped in buildings:
        return stripped
    seen = [craft[r["id"]]["machineId"] for r in recipes if r["machine"] == machine_id and r["id"] in craft]
    return max(set(seen), key=seen.count) if seen else None


def item_kind(item: dict) -> str:
    iid = item["id"]
    if item.get("transportMode") == "pipe" or iid.startswith("item_liquid_"):
        return "liquid"
    if iid.startswith("item_gas_"):
        return "gas"
    return "solid"


def convert_recipe(r: dict) -> dict:
    tags: list[str] = []
    notes: list[str] = []
    outputs = [{"item": o["itemId"], "qty": float(o["amount"])} for o in r["outputs"]]

    if "availability" in r:
        tags.append("event")
    if r.get("requiredGasEnv"):
        tags += ["needs_env", f"env:{r['requiredGasEnv']}"]
    if r.get("producedGasEnv"):
        tags += ["env_source", f"provides_env:{r['producedGasEnv']}"]
    if r.get("producedPowerW"):
        tags.append("generator")

    if r.get("byproducts"):
        tags.append("random")
        if r.get("byproductExclusive"):
            # Exclusive branches: each craft yields EITHER the main output OR the byproduct.
            p = sum(b["probability"] for b in r["byproducts"]) / 100.0
            outputs = [{"item": o["item"], "qty": o["qty"] * (1 - p)} for o in outputs]
        for b in r["byproducts"]:
            outputs.append({"item": b["itemId"], "qty": b["amount"] * b["probability"] / 100.0})
        notes.append("outputs are expected values of a random recipe; needs buffering in layout")

    out = {
        "id": r["id"],
        "machine": r["facilityId"],
        "time_s": float(r["craftingTime"]),
        "inputs": [{"item": i["itemId"], "qty": float(i["amount"])} for i in r["inputs"]],
        "outputs": outputs,
        "power_out_w": float(r.get("producedPowerW", 0)),
        "tags": tags,
    }
    if notes:
        out["notes"] = "; ".join(notes)
    return out


def extractor_recipes(tables_ref: str, item_ids: set[str]) -> tuple[list[dict], list[dict]]:
    buildings = fetch_json(TABLES_REPO, tables_ref, "TableCfg/FactoryBuildingTable.json")
    miners = fetch_json(TABLES_REPO, tables_ref, "TableCfg/FactoryMinerTable.json")
    pumps = fetch_json(TABLES_REPO, tables_ref, "TableCfg/FactoryFluidPumpInTable.json")
    gas_miners = fetch_json(TABLES_REPO, tables_ref, "TableCfg/FactoryGasMinerTable.json")

    machines, recipes = [], []
    for mid, m in miners.items():
        machines.append({
            "id": mid, "name": {"zh": f"矿机 {mid}", "en": f"Miner {mid}"},
            "power_w": float(buildings.get(mid, {}).get("powerConsume", 0)), "kind": "extractor",
        })
        for e in m["mineable"]:
            if e["miningItemId"] not in item_ids:
                continue
            ci = e["consumeItem"]
            recipes.append({
                "id": f"mine:{mid}:{e['miningItemId']}", "machine": mid,
                "time_s": m["msPerRound"] / 1000.0,
                "inputs": [{"item": ci["id"], "qty": float(ci["count"])}] if ci["id"] else [],
                "outputs": [{"item": e["miningItemId"], "qty": float(e["produceRate"])}],
                "power_out_w": 0.0, "tags": ["extractor"],
                "notes": "stands on an ore node of that ore",
            })
    for pid, p in pumps.items():
        machines.append({
            "id": pid, "name": {"zh": f"水泵 {pid}", "en": f"Pump {pid}"},
            "power_w": float(buildings.get(pid, {}).get("powerConsume", 0)), "kind": "extractor",
        })
        for liq in p["enableLiquidIds"]:
            if liq not in item_ids:
                continue
            recipes.append({
                "id": f"pump:{pid}:{liq}", "machine": pid, "time_s": p["msPerRound"] / 1000.0,
                "inputs": [], "outputs": [{"item": liq, "qty": 1.0}],
                "power_out_w": 0.0, "tags": ["extractor"],
                "notes": "volume per round assumed 1 (not in table); needs a matching source",
            })
    for gid, g in gas_miners.items():
        machines.append({
            "id": gid, "name": {"zh": "气体收集泵", "en": "Gas Extractor"},
            "power_w": float(buildings.get(gid, {}).get("powerConsume", 0)), "kind": "extractor",
        })
        for e in g["mineable"]:
            if e["miningItemId"] not in item_ids:
                continue
            recipes.append({
                "id": f"gas:{gid}:{e['miningItemId']}", "machine": gid, "time_s": g["msPerRound"] / 1000.0,
                "inputs": [], "outputs": [{"item": e["miningItemId"], "qty": float(e["produceRate"])}],
                "power_out_w": 0.0, "tags": ["extractor"],
                "notes": "stands on a gas vent of that gas",
            })
    return machines, recipes


def fix_dispersers(recipes: list[dict], tables_ref: str) -> None:
    """A gas dispersing unit takes `consumeRate` of its gas a minute, not a second."""
    table = fetch_json(TABLES_REPO, tables_ref, "TableCfg/FactoryVaporizerTable.json")
    rate = {g["consumeItem"]: float(g["consumeRate"]) for v in table.values() for g in v["groups"]}
    for r in recipes:
        if "env_source" in r["tags"] and len(r["inputs"]) == 1 and r["inputs"][0]["item"] in rate:
            r["time_s"] = 60.0
            r["inputs"][0]["qty"] = rate[r["inputs"][0]["item"]]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--recipes-ref", default=RECIPES_REF)
    ap.add_argument("--tables-ref", default=TABLES_REF)
    args = ap.parse_args()

    src = fetch_json(RECIPES_REPO, args.recipes_ref, "endfield_recipes.json")
    hubs = fetch_json(TABLES_REPO, args.tables_ref, "TableCfg/FactoryHubTable.json")
    belts = fetch_json(TABLES_REPO, args.tables_ref, "TableCfg/FactoryGridBeltTable.json")
    pipes = fetch_json(TABLES_REPO, args.tables_ref, "TableCfg/FactoryLiquidPipeTable.json")

    items = [{
        "id": i["id"], "name": i["names"], "kind": item_kind(i),
        "raw": bool(i.get("isBaseResource")), "tier": i.get("tier"), "category": i.get("category"),
    } for i in src["items"]]
    item_ids = {i["id"] for i in items}

    machines = [{
        "id": f["id"], "name": f["names"], "power_w": float(f.get("powerConsumption", 0)),
        "kind": f.get("category", "production"),
    } for f in src["facilities"]]
    recipes = [convert_recipe(r) for r in src["recipes"]]
    fix_dispersers(recipes, args.tables_ref)

    ex_machines, ex_recipes = extractor_recipes(args.tables_ref, item_ids)
    machines += ex_machines
    recipes += ex_recipes

    buildings = fetch_json(TABLES_REPO, args.tables_ref, "TableCfg/FactoryBuildingTable.json")
    craft = fetch_json(TABLES_REPO, args.tables_ref, "TableCfg/FactoryMachineCraftTable.json")
    for machine in machines:
        bid = building_id(machine["id"], recipes, craft, buildings)
        machine["ports"] = port_counts(buildings[bid]) if bid in buildings else None

    belt_ms = next(iter(belts.values()))["beltData"]["msPerRound"]
    pipe = next(iter(pipes.values()))["pipeData"]

    pack = {
        "id": f"endfield-{src['gameVersion']}",
        "game": "Arknights: Endfield",
        "version": src["gameVersion"],
        "sources": {
            RECIPES_REPO: args.recipes_ref,
            TABLES_REPO: args.tables_ref,
        },
        "defaults": {
            "base_power_w": float(hubs["sp_hub_1"]["powerGenerate"]),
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
