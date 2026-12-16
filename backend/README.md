# ark-solver

Steady-state evaluator for production-line graphs: given a line, it computes what every belt carries and how fast every machine runs.

It knows nothing about any game. Game content (items, recipes, machines, how a line is described) lives in `../game`, which turns a line into the graph below.

## Run

```bash
uv sync
uv run pytest
uv run uvicorn ark_solver.api:app --reload    # POST /evaluate, docs at /docs
```

```python
from ark_solver import evaluate
result = evaluate({"nodes": [...], "edges": [...]})
```

## Input: a graph

All quantities are per minute.

```json
{
  "nodes": [
    {"id": "packer", "kind": "core", "rate": 6,
     "inputs": {"parts": 10, "bottles": 5}, "outputs": {"drink": 1}},
    {"id": "s1", "kind": "split"},
    {"id": "m1", "kind": "merge"}
  ],
  "edges": [
    {"id": "e1", "source": "s1", "target": "packer", "target_port": "parts", "cap": 30}
  ]
}
```

| Node kind | Meaning | Edges |
|---|---|---|
| `core` | Has named ports with coefficients. One run consumes `inputs[p]` units through input port `p` and produces `outputs[p]` units through output port `p`. At most `rate` runs per minute. | exactly one per port |
| `split` | Passes its in-edge on round-robin. A blocked out-edge gives its share to the others. | 1 in, ≥ 1 out |
| `merge` | Takes from its in-edges round-robin. An empty in-edge gives its turn to the others. | ≥ 1 in, 1 out |

| Edge field | Meaning |
|---|---|
| `source`, `target` | Node ids. Each edge carries one kind of item. |
| `cap` | Max units per minute. `null` means unlimited. |
| `source_port` | The output port it leaves from. Required when the source is a core, not allowed otherwise. |
| `target_port` | The input port it plugs into. Required when the target is a core, not allowed otherwise. |

Coefficients belong to the core, not to the edge, so rewiring only touches edges. Because every port must have exactly one edge, a core that lacks a supplier or an outlet is rejected instead of quietly running without it.

A core with no input ports is a source, and one with no output ports is a sink. A core with `rate` 0 never runs: as a source it offers nothing, as a sink it accepts nothing.

## Output

| Field | Meaning |
|---|---|
| `edges[id].flow` | `f`: what the edge carries. |
| `edges[id].offer` | `o`: what the source side could send if the target took everything. |
| `edges[id].accept` | `a`: what the target side could take if the source sent everything. |
| `nodes[id].throughput` | Core: runs per minute. Split or merge: units per minute. |
| `nodes[id].utilization` | Core only: runs ÷ `rate`. |
| `unique` | `false` when the proven maximum and minimum total flows differ beyond tolerance. The result holds the maximum, and `lower` holds the one with the smallest in the same form (`edges`, `nodes`, `residual`). |
| `residual` | Largest violation of any equation below. Should be about 0. |

## Model

Per edge `e`: `f_e = min(o_e, a_e)`. The source node defines `o_e` and the target node defines `a_e`. `α_e` and `β_e` are the coefficients of the ports edge `e` plugs into.

```
core n    x_n = min( X_n, min_{i∈In} o_i/α_i, min_{j∈Out} a_j/β_j )
          a_i = min( cap_i, α_i · min( X_n, min_{k∈In\{i}} o_k/α_k, min_{j∈Out} a_j/β_j ) )
          o_j = min( cap_j, β_j · min( X_n, min_{i∈In} o_i/α_i, min_{k∈Out\{j}} a_k/β_k ) )

split n   a_i = min( cap_i, Σ_{j∈Out} a_j )
          o_j = min( cap_j, L ),   Σ_{k∈Out\{j}} min(a_k, L) + L = o_i

merge n   o_j = min( cap_j, Σ_{i∈In} o_i )
          a_i = min( cap_i, L ),   Σ_{k∈In\{i}} min(o_k, L) + L = a_j
```

Conservation (`f_i = α_i·x_n`, `f_j = β_j·x_n`, flow in = flow out at splits and merges) follows from these.

## Solving

- **`iterate`** applies the equations as updates, starting from the upper bounds, until nothing changes.
- **`milp`** encodes the same equations for HiGHS, with one binary per `min` branch. Its unknowns are `o`, `a` and the levels. Its objective is the total flow `Σ_e min(o_e, a_e)`. With an objective, flow in = flow out is also written at every split and merge: it follows from the equations and changes no solution, but the solver needs it to prove the optimum quickly on rings of splits and merges.
- **`auto`** (default) first checks for a cycle, ignoring edge directions. Without one the steady state is unique and is computed directly: hang each tree from a root, then one pass from the leaves to the root and one back, applying each node's equations once per pass. With one it computes bounds on every variable (next paragraph), and runs the MILPs of the uniqueness check below only if the bounds do not give the answer. `method` in the result is `direct`, `bounds` or `milp` accordingly. Each connected component is solved independently. If both extrema are proven for every cyclic component, the combined states give the global extrema. If any check times out, `unique` is `null` and the report contains one state.

For a graph with a cycle, the solver first peels leaves from the undirected graph. At each leaf, the variable the leaf determines depends only on branches already processed, so its value is known. `bounds.py` then pushes a lower and an upper bound for every other variable through the equations until they stop changing. What one branch of a split accepts (or one branch of a merge offers) lowers what is left for the other branches, so there the opposite bound is used. Two cases need no MILP (proofs in `docs/model.pdf`):

- All bounds meet: the steady state is unique and this is it.
- No variable that is still open lowers another one: the upper bounds are the steady state with the largest flow on every edge, the lower bounds the one with the smallest.

Otherwise the MILP takes the variables whose bounds meet as constants and the new upper bounds for the rest. Both objective directions reuse them. Every original edge still counts in the objective.

### How often each case occurs

The solver treats each connected component by itself, so the unit counted here is the connected component, not the line. Only the components in the last case go to the MILP; the rest of the same line does not.

| Case | Components of player-made lines | Components of random lines |
|---|---|---|
| No cycle: computed directly | 80 (62.5%) | 362 (16.3%) |
| Cycle, all bounds meet | 37 (28.9%) | 1459 (65.8%) |
| Cycle, no open variable lowers another one | 0 | 118 (5.3%) |
| Cycle, otherwise: MILP | 11 (8.6%) | 278 (12.5%) |
| Total | 128 (from 19 lines) | 2217 (from 2000 lines) |

Player-made lines are the `community_*` examples in `../game/examples`. Of the 80 components without a cycle, 57 come from two of the lines, and at least half of the 80 have at most 3 nodes. Random lines come from a generator that joins machines, splits and merges at random.

### More than one steady state

The equations can have several solutions. Two situations cause it:

- **A loop that must be primed.** Seeds grow plants that give seeds: "nothing runs" and "everything runs" both satisfy the equations.
- **A possible deadlock.** One machine sends two products to the same machine: "A waits for B's product to clear, B waits for A's product to arrive" also satisfies them. This needs no directed cycle.

With `check_unique` (default on), the solver finds the solutions with the largest and the smallest total flow, from the bounds or with two MILPs. If they differ, `unique` is `false`, the result reports the largest and `lower` the smallest. The comparison measures total edge flow. Different offer or accept values, or different flow distributions with the same total, can share an objective value.

Without the check, a graph with several steady states returns an arbitrary one: where the iteration lands depends on its path. A graph with no cycle even when edge directions are ignored always has exactly one, and skips the check.

Buffer sizes play no part: this is the steady state only.

## Speed

Random graphs, both methods agreeing on every graph with a unique steady state:

| Edges | Iteration | Uniqueness check (2 MILPs) |
|---|---|---|
| ~60 | 2–10 ms | ~50 ms |
| ~250 | 10–80 ms | ~0.2 s |
| ~770 | ~50 ms | ~3 s |
