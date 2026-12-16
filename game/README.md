# ark-game

Game content for the production-line tools: game data, the format a line is described in, and the translation of a line into the graph `../backend` evaluates.

The solver never sees anything in this package. The only thing that crosses the boundary is the graph.

```
layout (this package) ──compile──▶ graph ──▶ ark_solver.evaluate ──▶ result ──report──▶ game terms
```

## Run

```bash
uv sync
uv run ark-eval examples/soft_drink.json            # --json for the full report
uv run pytest
uv run ark-web                                      # the editor and its API, http://localhost:8000
uv run python scripts/build_endfield_pack.py        # rebuild data/endfield-<ver>.json
uv run python scripts/fetch_icons.py                # download missing icons into data/icons/
```

```python
from ark_game import evaluate_layout
report = evaluate_layout({"game": "endfield-1.7", "nodes": [...], "links": [...]})
```

## Describing a line: the layout

A layout lists the facilities that are built and the belts or pipes between them. Map positions are not part of it.

```json
{
  "game": "endfield-1.7",
  "nodes": [
    {"id": "ore",     "type": "depot_out", "item": "item_iron_ore"},
    {"id": "furnace", "type": "machine",   "recipe": "furnance_iron_nugget_1"},
    {"id": "split",   "type": "splitter"},
    {"id": "fitting", "type": "machine",   "recipe": "component_iron_cmpt_1"},
    {"id": "shaper",  "type": "machine",   "recipe": "shaper_iron_bottle_1"},
    {"id": "parts",   "type": "depot_in"},
    {"id": "bottles", "type": "depot_in"}
  ],
  "links": [
    {"source": "ore",     "target": "furnace"},
    {"source": "furnace", "target": "split"},
    {"source": "split",   "target": "fitting"},
    {"source": "split",   "target": "shaper"},
    {"source": "fitting", "target": "parts"},
    {"source": "shaper",  "target": "bottles"}
  ]
}
```

### Nodes

Every node has a unique `id` and a `type`.

| `type` | Extra fields | Links | Meaning |
|---|---|---|---|
| `machine` | `recipe`, `speed` (default 1) | per recipe, within the machine's ports | One machine running one recipe. Covers production machines, thermal banks, miners and pumps. `speed` scales the recipe rate: 0.5 for a miner on a low-purity node. |
| `splitter` | | ≤ 1 in, ≤ 3 out | Round-robin; a blocked output gives its share to the others. |
| `converger` | | ≤ 3 in, ≤ 1 out | Round-robin; an empty input gives up its turn. |
| `depot_out` | `item` | ≤ 1 out | Depot pickup port, 30/min. |
| `depot_in` | | ≤ 1 in | Depot deposit port, 30/min. Solids only. |
| `limiter` | `rate` | ≤ 1 in, ≤ 1 out | Lets at most `rate` units per minute through. |

One node is one machine. Three furnaces are three nodes, because which belt feeds which machine changes the result.

### Links

| Field | Meaning |
|---|---|
| `source`, `target` | Node ids. One link is one belt or pipe. Two links between the same pair are two belts. |
| `item` | What it carries. Usually worked out from the source; needed only where that is ambiguous. |
| `id` | Optional. Defaults to `l0`, `l1`, … by position. |

A link is a belt (30/min) if its item is a solid and a pipe (120/min) otherwise.

### What is checked

Compiling fails with a list of problems when:

- a machine receives an item its recipe does not use;
- a machine uses more belt or pipe ports than it has;
- a splitter, converger, limiter or depot port has too many links;
- one belt would carry two different items (mixed belts are not supported);
- a liquid is sent to the depot.

A port with no link is not a problem. An input nothing supplies is offered 0, a product with nowhere to go is accepted at 0: the machine stands still. The same holds for an unconnected side of a splitter, converger, limiter or depot port. A link between such pieces that nothing feeds has `item: null` in the report.

## The report

| Field | Meaning |
|---|---|
| `nodes[].utilization` | How hard each machine runs: its rate ÷ its full rate. |
| `links[].flow` | Units per minute on each belt or pipe, next to its `cap`. |
| `depot` | Net units per minute into the depot, per item. Negative means drawn down. |
| `power` | Static check: every machine's nameplate draw against the core plus thermal banks. Power does not affect the flows. |
| `unique` | `false` when the proven maximum and minimum total flows differ. A skipped or incomplete check on a cyclic component gives `null`. The report itself is the one with the most flow; `lower` is the one with the least, in the same form (`nodes`, `links`, `depot`, `power`). |
| depot ports, limiters | Reported like machines: `utilization` against their rate. |

## How a layout becomes a graph

| Facility | Graph |
|---|---|
| splitter, converger | one `split`, one `merge` |
| depot port, limiter | one `core` (rate 30, or the limiter's rate) with ports `in` and/or `out`, coefficient 1 |
| machine | one `core` with rate `60 / time_s × speed`. It has one port per recipe item, named after the item, with the recipe quantity as coefficient. An item arriving on several links passes through a `merge` first; a product leaving on several links passes through a `split`. The edge between that merge or split and the core is capped at the sum of those links' caps (two belts: 60). |

Recipe quantities go on the cores; links become edges that only say what they connect and their cap.

Graph ids: facilities and links keep their ids. The extra node and edge for item `X` of machine `M` are both named `M/in/X` or `M/out/X`. Where nothing is connected, the compiler puts a dead end: a `core` with rate 0 and one port, joined by one edge; both are named `M/in/X` or `M/out/X` at a machine, `F/in` or `F/out` at another facility `F`.

## Web API (`ark-web`)

| Route | Returns |
|---|---|
| `GET /api/packs`, `/api/packs/{id}` | pack ids; one pack's items, machines and recipes |
| `GET /api/examples`, `/api/examples/{id}` | the layouts in `examples/` |
| `POST /api/evaluate` | body `{layout, options?}`; the report, or `422 {problems: [...]}` |
| `GET /icons/{pack}/{items,machines,logistics}/{id}.webp` | icons, see `data/icons/NOTICE.md` |
| `GET /` | the built editor from `../frontend/dist`, when it exists |

A layout may carry a `positions` object (node id → x, y) that the editor uses; evaluation ignores it. The same goes for `zones` (node id → frame name) and `frames` (name → x, y, width, height of each frame; a frame named only in `zones` is drawn around its facilities): the editor arranges each frame by itself, and shows the links between frames as underground (a stub at each end).

## Data pack (`data/endfield-1.7.json`)

Built by `scripts/build_endfield_pack.py` from the datamined v1.7 tables: [rmxlinux/EndfieldData, folder `TableCfg`](https://github.com/rmxlinux/EndfieldData/tree/3ac2c39c0b9ceafd6d8d656b34b0ba62b988195b/TableCfg). The tables are not in this repository; the script downloads the ones it needs to `data/.cache/` (about 49 MB, not in git). Its docstring says which table gives what, and the pinned commit is in the pack's `sources`. Miners and pumps are machines whose recipes have no inputs (the hydro rig takes water); the waste treatment unit, the sewage inlet, the thermal bank and the gas dispersing unit are machines whose recipes have no outputs.

These values are not from the tables:

- **Depot cap:** a flat 90000 per item, as a placeholder. It is not used by the steady state.
- **Pump rate:** one unit per second (60/min). The table gives the period only.
- **Waste treatment rate:** one unit per round, which makes 30/min for the waste treatment unit and 120/min for the sewage inlet. The tables give the period only.
- **Random recipes:** outputs are expected values.
