"""Record a run so the 3D viewer can play it back.

Run:  python record.py                 (5 simulated minutes of the three-role warehouse)
      python record.py 600             (10 minutes)
Then open viewer/index.html in your browser.

The simulation stays in Python (ops.py). This script runs it and saves a
snapshot 10 times per simulated second into viewer/replay.js. The browser
page reads that file and draws it in 3D.
"""
import json
import sys
from pathlib import Path

from layout import Warehouse
from ops import OpsSimulation

DT = 0.05  # simulation step, seconds
SAMPLE_EVERY = 2  # save one frame every 2 steps = 10 frames per second
LAYOUT = "layouts/big.json"


def pallet_code(p):
    """0 = nothing, 1 = inbound pallet, 2 = picked order pallet, 3 = wrapped pallet, 4 = empty pallet."""
    if p is None:
        return 0
    if p.kind == "empty" or (p.kind == "order" and p.cases == 0):
        return 4
    if p.wrapped:
        return 3
    return 1 if p.kind == "inbound" else 2


def record(seconds=300, layout_path=LAYOUT, out="viewer/replay.js"):
    wh = Warehouse(layout_path)
    sim = OpsSimulation(wh)
    frames = []
    step = 0
    while sim.time < seconds:
        sim.step(DT)
        step += 1
        if step % SAMPLE_EVERY:
            continue
        frames.append({
            "t": round(sim.time, 2),
            "r": [[round(r.pose[0], 3), round(r.pose[1], 3), r.label, round(r.battery, 1),
                   ([list(r.next)] if r.next else []) + [list(c) for c in r.path],
                   pallet_code(r.carrying)]
                  for r in sim.robots],
            "p": {  # what sits at each station, in the same order as "places" below
                "I": [pallet_code(p) for p in sim.docks.values()],
                "B": [pallet_code(p) for p in sim.buffer.values()],
                "W": [pallet_code(p) for p in sim.prewrap.values()],
                "Z": [pallet_code(p) for p in sim.postwrap.values()],
                "X": [pallet_code(w.infeed) for w in sim.wrappers],
                "Y": [pallet_code(w.outfeed) for w in sim.wrappers],
            },
            "el": [list(c) for c in sim.empties],  # storage locations holding an empty pallet
            "e": [sim.palomat_stock] + list(sim.drops.values()) if sim.palomat else [],  # empty-pallet stacks (Step 8)
            "w": [round(1 - w.wrapping[1] / sim.cfg["wrap_seconds"], 2) if w.wrapping else -1 for w in sim.wrappers],
            "s": [sim.count["orders_picked"], sim.count["wrapped"], sim.count["shipped"],
                  len(sim.done_tasks), sim.count["stored"]],
        })
    data = {
        "name": wh.name,
        "map": ["".join(row) for row in wh.grid],
        "robots": [{"name": r.name, "role": r.role, "color": "#%02x%02x%02x" % r.color}
                   for r in sim.robots],
        "places": {"I": [list(c) for c in sim.docks], "B": [list(c) for c in sim.buffer], "W": [list(c) for c in sim.prewrap],
                   "Z": [list(c) for c in sim.postwrap], "X": [list(w.infeed_cell) for w in sim.wrappers],
                   "Y": [list(w.outfeed_cell) for w in sim.wrappers]},
        "stacks": ([list(sim.palomat)] + [list(c) for c in sim.drops]) if sim.palomat else [],
        "stack_max": [sim.cfg["palomat_capacity"]] + [sim.cfg["empty_stack"]] * len(sim.drops),
        "fps": 1 / (DT * SAMPLE_EVERY),
        "frames": frames,
    }
    Path(out).parent.mkdir(exist_ok=True)
    Path(out).write_text("window.REPLAY = " + json.dumps(data, separators=(",", ":")) + ";\n")
    s = sim.stats()
    print(f"recorded {seconds:.0f}s: {s['orders_picked']} orders picked, {s['wrapped']} pallets wrapped, "
          f"{s['shipped']} shipped -> {out}")


if __name__ == "__main__":
    record(float(sys.argv[1]) if len(sys.argv) > 1 else 300)
