"""Download item, machine and logistics icons for a game pack into data/icons/<pack>/.

    uv run python scripts/fetch_icons.py            # skips files that already exist

Sources (see data/icons/NOTICE.md):
  items      github.com/OoWJZZoO/endfield-recipes  assets/items/<id>.webp   (pinned commit)
  machines   static.warfarin.wiki/v4/itemicon/<item id of the building>.webp
  logistics  same host, the item ids in LOGISTICS below
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACK = "endfield-1.7"
RECIPES_REPO = "https://raw.githubusercontent.com/OoWJZZoO/endfield-recipes/165138ebd0cfa35866cf6c99d82fa9f343bf5a18"
WIKI = "https://static.warfarin.wiki/v4/itemicon"

# layout node type -> item id of the thing you place in game
LOGISTICS = {
    "splitter": "item_log_splitter",
    "converger": "item_log_converger",
    "limiter": "item_log_conditioner",
    "depot_out": "item_port_unloader_1",
    "depot_in": "item_port_loader_1",
    "belt": "item_log_belt_01",
    "pipe": "item_log_pipe_01",
}
# machine id in the pack -> candidates for its icon, first hit wins
MACHINE_ICON = {
    "liquid_clean_gate_1": ["item_port_liquid_clean_gate_1", "item_port_liquid_cleaner_1"],
}


def machine_candidates(machine_id: str) -> list[str]:
    if machine_id in MACHINE_ICON:
        return MACHINE_ICON[machine_id]
    return [machine_id if machine_id.startswith("item_port_") else f"item_port_{machine_id}"]


def fetch(urls: list[str], dest: Path) -> str:
    if dest.exists():
        return "kept"
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "icon-fetch"})
            data = urllib.request.urlopen(req, timeout=30).read()
        except (urllib.error.URLError, TimeoutError):
            continue
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":  # a missing icon comes back as an HTML page
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            return "new"
    return "MISSING"


def main() -> None:
    pack = json.loads((ROOT / "data" / f"{PACK}.json").read_text(encoding="utf-8"))
    out = ROOT / "data" / "icons" / PACK
    jobs: list[tuple[list[str], Path]] = []
    for item in pack["items"]:
        jobs.append(([f"{RECIPES_REPO}/assets/items/{item['id']}.webp", f"{WIKI}/{item['id']}.webp"],
                     out / "items" / f"{item['id']}.webp"))
    for machine in pack["machines"]:
        jobs.append(([f"{WIKI}/{c}.webp" for c in machine_candidates(machine["id"])]
                     + [f"{RECIPES_REPO}/assets/facilities/{machine['id']}.webp"],
                     out / "machines" / f"{machine['id']}.webp"))
    for node_type, item_id in LOGISTICS.items():
        jobs.append(([f"{WIKI}/{item_id}.webp"], out / "logistics" / f"{node_type}.webp"))

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda job: fetch(*job), jobs))
    for status in ("new", "kept", "MISSING"):
        print(f"{status}: {results.count(status)}")
    missing = [str(dest.relative_to(out)) for (_, dest), r in zip(jobs, results) if r == "MISSING"]
    if missing:
        print("missing:", *missing, sep="\n  ")
        sys.exit(1)


if __name__ == "__main__":
    main()
