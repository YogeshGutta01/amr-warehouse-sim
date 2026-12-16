"""Layout editor back end (Step 6, feature C).

The browser editor (dashboard/editor.html) draws the map; this module does the
checking, saving and comparing:

  check(data)            -> counts (storage locations, buffer, robots...) and problems
  save(name, data)       -> layouts/<name>.json, only if the check finds no errors
  compare(names, mins)   -> run each saved layout for `mins` simulated minutes, same settings
"""
import json
import math
import re
import tempfile
from collections import deque
from pathlib import Path

from layout import ARROWS, BLOCKED, NO_THROUGH, Warehouse

LAYOUTS = Path(__file__).parent / "layouts"
ALLOWED = set(".#=+BCDIWXYZukrSPME") | set(ARROWS)
NEEDED = {"I": "an inbound location", "W": "a pre-wrap STP", "Z": "a post-wrap STP",
          "X": "a wrapper infeed", "Y": "a wrapper outfeed", "C": "a charger",
          "u": "a putaway parking spot", "k": "a picker parking spot", "r": "a wrap parking spot"}
NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")


def list_layouts():
    out = []
    for path in sorted(LAYOUTS.glob("*.json")):
        try:
            data = json.loads(path.read_text())
            result = check(data)
        except (ValueError, KeyError):
            continue
        out.append({"file": path.name, "name": data.get("name", path.stem), "ok": not result["errors"],
                    **result["counts"]})
    return out


def load(file):
    path = LAYOUTS / Path(file).name  # never outside layouts/
    return json.loads(path.read_text())


def _warehouse(data):
    """Warehouse() reads a file, so write the layout to a temporary one."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(data, f)
    try:
        return Warehouse(f.name)
    finally:
        Path(f.name).unlink(missing_ok=True)


def check(data):
    """Count what the layout has, and list anything that would stop it working."""
    rows = data.get("map") or []
    errors, warnings = [], []
    if not rows or any(len(r) != len(rows[0]) for r in rows):
        return {"counts": {}, "errors": ["The map must be a rectangle."], "warnings": [], "unreachable": []}
    bad = {ch for row in rows for ch in row} - ALLOWED
    if bad:
        errors.append("Unknown cell types: " + " ".join(sorted(bad)))
        return {"counts": {}, "errors": errors, "warnings": [], "unreachable": []}
    wh = _warehouse({"name": data.get("name", "draft"), "map": rows, "operations": data.get("operations", {})})
    n = lambda ch: len(wh.cells_of.get(ch, []))
    counts = {"cols": wh.cols, "rows": wh.rows, "storage": len(wh.rack_faces), "buffer": n("B"),
              "inbound": n("I"), "doors": n("D"), "prewrap": n("W"), "postwrap": n("Z"),
              "chargers": n("C"), "putaway": n("u"), "pickers": n("k"), "wrap": n("r")}
    for ch, what in NEEDED.items():
        if not n(ch):
            errors.append(f"Add at least {what} ({ch}).")
    if counts["storage"] == 0:
        errors.append("Add racks (#) with aisle cells beside them: those are the storage locations.")
    if n("X") != n("Y"):
        warnings.append("Each wrapper needs one infeed X and one outfeed Y on its right: unpaired ones are not used.")
    robots = n("u") + n("k") + n("r")
    if robots and n("C") < math.ceil(robots / 3):
        warnings.append(f"{n('C')} chargers for {robots} robots: about one per 3 robots avoids queues.")

    # Can robots reach everything? Flood-fill from the parking spots. Stations and
    # parking can be entered but not driven through (same rule as the planner).
    starts = [c for ch in "ukr" for c in wh.cells_of.get(ch, [])]
    seen, todo = set(starts), deque(starts)
    while todo:
        cell = todo.popleft()
        if cell in wh.no_through and cell not in starts:
            continue  # reached it, but can't go on through it
        for nxt in wh.neighbors(cell):
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    targets = {c for ch in "IBWXYZCME" for c in wh.cells_of.get(ch, [])} | set(wh.rack_faces) | set(starts)
    unreachable = sorted(targets - seen)
    if starts and unreachable:
        errors.append(f"{len(unreachable)} stations, parking spots or storage locations can't be reached "
                      "(marked on the map).")
    bad_points = []
    if data.get("points"):  # Step 9: the LM/AP point map
        import pointmap
        p_err, p_warn, bad_points = pointmap.check(rows, data["points"], data.get("paths", []))
        errors += ["Point map: " + e for e in p_err]
        warnings += ["Point map: " + w for w in p_warn]
        counts["lm"] = sum(1 for p in data["points"] if p["type"] == "LM")
        counts["ap"] = sum(1 for p in data["points"] if p["type"] == "AP")
        counts["paths"] = len(data.get("paths", []))
    return {"counts": counts, "errors": errors, "warnings": warnings, "unreachable": [list(c) for c in unreachable],
            "bad_points": bad_points}


def save(name, data):
    if not NAME.match(name or ""):
        return {"ok": False, "errors": ["Name: lowercase letters, digits, - and _ only."]}
    result = check(data)
    if result["errors"]:
        return {"ok": False, **result}
    data = {"name": data.get("name") or name, "legend": data.get("legend", {}),
            "operations": data.get("operations", {}), "map": data["map"],
            **({"points": data["points"], "paths": data.get("paths", [])} if data.get("points") else {})}
    text = json.dumps({k: v for k, v in data.items() if k not in ("points", "paths")}, indent=2)
    if "points" in data:  # the point map: one point or path per line keeps the file readable
        text = text[:-2] + ',\n  "points": [\n' + ",\n".join("    " + json.dumps(p) for p in data["points"]) + \
            '\n  ],\n  "paths": [\n' + ",\n".join("    " + json.dumps(p) for p in data["paths"]) + "\n  ]\n}"
    (LAYOUTS / f"{name}.json").write_text(text + "\n")
    return {"ok": True, "file": f"{name}.json", **result}


def run(file, minutes=20, seed=1):
    """Run one saved layout headless and measure it."""
    from alerts import Monitor
    from ops import OpsSimulation
    sim = OpsSimulation(Warehouse(str(LAYOUTS / Path(file).name)), seed=seed)
    mon = Monitor(sim)
    busy = {}
    while sim.time < minutes * 60:
        sim.step(0.05)
        mon.update()
    for role, samples in mon.busy.items():
        busy[role] = round(100 * sum(samples) / max(1, len(samples)))
    s = sim.stats()
    hours = minutes / 60
    return {"file": file, "minutes": minutes,
            "orders_per_hour": round(s["orders_picked"] / hours),
            "pallets_wrapped_per_hour": round(s["wrapped"] / hours),
            "putaway_per_hour": round(s["stored"] / hours),
            "avg_task_s": round(s["avg_task_s"]),
            "wait_s_per_robot": round(s["wait_s"] / len(sim.robots), 1),
            "busy": busy,
            "lowest_battery": round(min(r.battery for r in sim.robots)),
            "alerts": [a["text"] for a in mon.alerts() if a["level"] != "info"][:4]}


def compare(files, minutes=20):
    return [run(f, minutes) for f in files[:4]]
