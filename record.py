"""Record a fleet run so the 3D viewer can play it back.

Run:  python record.py            (5 simulated minutes)
      python record.py 600        (10 minutes)
Then open viewer/index.html in your browser.

The simulation itself stays in Python (sim.py). This script just runs it
and saves a snapshot of every robot 10 times per simulated second into
viewer/replay.js. The browser page reads that file and draws it in 3D.
"""
import json
import sys
from pathlib import Path

from layout import Warehouse
from sim import Simulation

DT = 0.05  # simulation step, seconds
SAMPLE_EVERY = 2  # save one frame every 2 steps = 10 frames per second


def record(seconds=300, layout_path="warehouse.json", out="viewer/replay.js"):
    wh = Warehouse(layout_path)
    sim = Simulation(wh)
    frames = []
    step = 0
    while sim.time < seconds:
        sim.step(DT)
        step += 1
        if step % SAMPLE_EVERY:
            continue
        frames.append({
            "t": round(sim.time, 2),
            "r": [[round(r.x, 3), round(r.y, 3), r.state, round(r.battery, 1),
                   ([list(r.next)] if r.next else []) + [list(c) for c in r.path]]
                  for r in sim.robots],
            "o": [list(o.pickup) for o in sim.waiting],
            "s": [len(sim.done), len(sim.waiting), sim.charges],
        })
    data = {
        "name": wh.name,
        "map": ["".join(row) for row in wh.grid],
        "robots": [{"name": r.name, "color": "#%02x%02x%02x" % r.color} for r in sim.robots],
        "fps": 1 / (DT * SAMPLE_EVERY),
        "frames": frames,
    }
    Path(out).parent.mkdir(exist_ok=True)
    Path(out).write_text("window.REPLAY = " + json.dumps(data, separators=(",", ":")) + ";\n")
    s = sim.stats()
    print(f"recorded {seconds:.0f}s: {s['done']} orders done, {s['charges']} charges -> {out}")


if __name__ == "__main__":
    record(float(sys.argv[1]) if len(sys.argv) > 1 else 300)
