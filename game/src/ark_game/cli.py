"""Evaluate a layout file from the command line:  uv run ark-eval examples/seed_loop.json"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ark_solver import GraphError

from .compile import LayoutError
from .layout import Layout
from .pack import load_pack
from .report import evaluate_layout


def main() -> None:
    ap = argparse.ArgumentParser(description="Evaluate the steady state of a production-line layout.")
    ap.add_argument("layout", help="layout JSON file")
    ap.add_argument("--lang", default="zh", help="language for item and machine names")
    ap.add_argument("--json", action="store_true", help="print the full report as JSON")
    args = ap.parse_args()

    layout = Layout.model_validate_json(Path(args.layout).read_text(encoding="utf-8"))
    pack = load_pack(layout.game)
    try:
        report = evaluate_layout(layout, pack)
    except (LayoutError, GraphError) as err:
        print("layout cannot be evaluated:", file=sys.stderr)
        for problem in err.problems:
            print(f"  - {problem}", file=sys.stderr)
        raise SystemExit(1) from None
    if args.json:
        print(report.model_dump_json(indent=1))
        return

    def item(i: str) -> str:
        return pack.item(i).name.get(args.lang, i)

    print("Nodes")
    for n in report.nodes:
        if n.type == "machine":
            name = pack.machine(n.machine).name.get(args.lang, n.machine)
            why = "; ".join(
                f"{label} {', '.join(item(i) for i in what)}"
                for label, what in (("short of", n.starved_by), ("cannot unload", n.blocked_by)) if what
            )
            print(f"  {n.id:14s} {name:10s} {n.utilization:6.1%}  {n.rate:7.2f} runs/min  {n.state}{'  (' + why + ')' if why else ''}")
        else:
            print(f"  {n.id:14s} {n.type:10s} {'':6s}  {n.rate:7.2f} /min")
    lower_links = {l.id: l.flow for l in report.lower.links} if report.lower else {}
    print("Links")
    for l in report.links:
        low = lower_links.get(l.id)
        lower = f"  (or {low:g})" if low is not None and abs(low - l.flow) > 1e-6 else ""
        print(f"  {l.id:8s} {l.source:>14s} -> {l.target:14s} {item(l.item) if l.item else '-':12s} {l.flow:7.2f} / {l.cap:g}{lower}")
    print("Depot, net per minute")
    for i, v in report.depot.items():
        lower = f"  (or {report.lower.depot[i]:+g})" if report.lower and abs(report.lower.depot[i] - v) > 1e-6 else ""
        print(f"  {item(i):12s} {v:+8.2f}{lower}")
    p = report.power
    print(f"Power: needs {p.demand_w:g} W, has {p.base_w:g} + {p.generated_w:g} W -> {'ok' if p.ok else 'NOT ENOUGH'}")
    if report.unique is False:
        print("Note: this line has more than one steady state (a loop that must be primed, or a "
              "possible deadlock). Shown: the one with the most flow; in brackets: the one with the least.")
    else:
        for w in report.warnings:
            print(f"Note: {w}")


if __name__ == "__main__":
    main()
