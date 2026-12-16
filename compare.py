"""Step 4: compare warehouse layouts and planners by the numbers.

Run:  python compare.py                 (every layout, both planners, 10 minutes)
      python compare.py 30              (30 simulated minutes each)
      python compare.py 10 layouts/wide-aisles.json warehouse.json

Every run gets the same stream of orders (same random seed), so the only
thing that changes is the layout or the planner. This is how layout
simulation tools are used: try a design in software before building it.
"""
import sys
import time
from pathlib import Path

from layout import Warehouse
from sim import PLANNERS, Simulation

DT = 0.05


def run(layout_path, planner, minutes=10, seed=1):
    sim = Simulation(Warehouse(layout_path), planner=planner, seed=seed)
    while sim.time < minutes * 60:
        sim.step(DT)
    return sim.stats(), len(sim.robots)


def layouts_from_args(args):
    if args:
        return args
    # only layouts with plain robots ('S'); the three-role layout runs in ops.py instead
    paths = ["warehouse.json"] + sorted(str(p) for p in Path("layouts").glob("*.json"))
    return [p for p in paths if Warehouse(p).cells_of.get("S")]


def main():
    minutes = float(sys.argv[1]) if len(sys.argv) > 1 else 10
    paths = layouts_from_args(sys.argv[2:])
    print(f"{minutes:g} simulated minutes per run, same orders every run\n")
    header = f"{'layout':<26}{'planner':<13}{'robots':>6}{'tasks/min':>11}{'avg task':>10}" \
             f"{'waiting/task':>14}{'m/task':>8}"
    print(header)
    print("-" * len(header))
    for path in paths:
        for planner in PLANNERS:
            t0 = time.perf_counter()
            s, n = run(path, planner, minutes)
            per = max(1, s["done"])
            print(f"{Path(path).stem:<26}{planner:<13}{n:>6}{s['per_min']:>11.1f}"
                  f"{s['avg_order_s']:>9.1f}s{s['wait_s'] / per:>13.2f}s{s['distance'] / per:>8.1f}"
                  f"   ({time.perf_counter() - t0:.0f}s to run)")
    print("\nwaiting/task = seconds robots spent blocked by other robots, per task delivered")
    print("m/task       = metres driven per task delivered")


if __name__ == "__main__":
    main()
