"""Fleet manager dashboard (Step 3), now running the Step 4 warehouse flow.

Run:  python dashboard.py                      (the three-role distribution centre)
      python dashboard.py layouts/other.json   (any layout with u/k/r parking spots)
It opens http://localhost:8000 in your browser.

How it fits together:

    browser (dashboard/index.html)            this file                ops.py / sim.py
    -------------------------------    HTTP    ------------------    ---------------
    asks "what's happening?" 5x/sec  ------->  GET  /api/state   -->  robots, pallets, tasks
    you create a pick task           ------->  POST /api/tasks   -->  sim.add_pick_task(...)
    you press "Charge" on a robot    ------->  POST /api/command -->  sim.command(...)

The simulation runs in a background thread in real time. A lock makes sure
the browser never reads the simulation halfway through a step.

Only Python's standard library is used: no web framework to install.
"""
import json
import threading
import time
import webbrowser
from collections import deque
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from layout import Warehouse
from ops import ROLES, OpsSimulation

HOST, PORT = "127.0.0.1", 8000
DT = 0.05  # simulation step, seconds
STATIC = Path(__file__).parent / "dashboard"
DEFAULT_LAYOUT = "layouts/two-way.json"  # Step 5 (Step 4 used layouts/three-roles.json)


def rgb(c):
    return "#%02x%02x%02x" % c


def pallet_json(p):
    return None if p is None else {"id": p.id, "kind": p.kind, "cases": p.cases, "wrapped": p.wrapped}


class Fleet:
    """Owns the simulation and everything the dashboard can do to it."""

    def __init__(self, layout_path=DEFAULT_LAYOUT):
        self.sim = OpsSimulation(Warehouse(layout_path))
        self.lock = threading.Lock()
        self.speed = 1.0
        self.running = True
        self.auto_every = self.sim.cfg["pick_task_every_s"]
        self.log = deque(maxlen=60)
        self.seen = dict(self.sim.count, tasks=0)
        by_role = {}
        for r in self.sim.robots:
            by_role.setdefault(r.role, []).append(r.name)
        self.say("Fleet started: " + ", ".join(f"{len(v)} {k}" for k, v in by_role.items()))

    def say(self, text):
        self.log.appendleft({"t": round(self.sim.time, 1), "text": text})

    def watch(self):
        """Turn changes in the simulation into lines in the activity log."""
        sim, c = self.sim, self.sim.count
        for task in sim.done_tasks[self.seen["tasks"]:]:
            self.say(f"Pick task #{task.id} ({len(task.orders)} orders) dropped on pre-wrap STP "
                     f"by {task.robot} in {task.done - task.created:.0f}s")
        self.seen["tasks"] = len(sim.done_tasks)
        msgs = {"received": "Inbound pallet arrived at a dock", "stored": "Pallet put away in storage",
                "buffered": "Storage full: pallet parked in the buffer",
                "wrapped": "Wrapper finished a pallet", "shipped": "Wrapped pallet shipped from post-wrap STP"}
        for key, text in msgs.items():
            if c[key] > self.seen[key]:
                self.say(text + (f" (x{c[key] - self.seen[key]})" if c[key] - self.seen[key] > 1 else ""))
                self.seen[key] = c[key]

    def loop(self):
        while True:
            start = time.perf_counter()
            with self.lock:
                if self.running:
                    steps = max(1, round(self.speed))  # fast-forward = more small steps
                    for _ in range(steps):
                        self.sim.step(DT * self.speed / steps)
                    self.watch()
            time.sleep(max(0.0, DT - (time.perf_counter() - start)))

    # ---- what the browser reads -------------------------------------------
    def task_json(self, t):
        return {"id": t.id, "orders": t.orders, "stops": len(t.lines), "picked": t.picked,
                "cases": sum(n for _, n in t.lines), "robot": t.robot, "requested": t.requested,
                "urgent": t.urgent, "status": t.status, "stp": t.stp,
                "age": round((t.done or self.sim.time) - t.created, 1)}

    def state(self):
        sim = self.sim
        with self.lock:
            robots = [{
                "name": r.name, "role": r.role, "color": rgb(r.color),
                "x": round(r.pose[0], 3), "y": round(r.pose[1], 3),  # pose: curved at corners
                "state": r.state, "label": r.label,
                "battery": round(r.battery, 1), "paused": r.paused, "busy": r.job is not None,
                "carrying": pallet_json(r.carrying),
                "path": ([list(r.next)] if r.next else []) + [list(c) for c in r.path],
                "distance": round(r.distance, 1),
            } for r in sim.robots]
            tasks = list(sim.tasks) + sim.active_tasks + sim.done_tasks[-12:][::-1]
            cpp = sim.cfg["cases_per_pallet"]
            return {
                "time": round(sim.time, 1), "running": self.running, "speed": self.speed,
                "auto": bool(sim.cfg["pick_task_every_s"]), "stats": sim.stats(),
                "robots": robots, "tasks": [self.task_json(t) for t in tasks],
                "docks": [[list(c), pallet_json(p)] for c, p in sim.docks.items()],
                "buffer": [[list(c), pallet_json(p)] for c, p in sim.buffer.items()],
                "prewrap": [[list(c), pallet_json(p)] for c, p in sim.prewrap.items()],
                "postwrap": [[list(c), pallet_json(p)] for c, p in sim.postwrap.items()],
                "wrapper": {"infeed": pallet_json(sim.infeed), "outfeed": pallet_json(sim.outfeed),
                            "wrapping": pallet_json(sim.wrapping[0]) if sim.wrapping else None,
                            "progress": 1 - sim.wrapping[1] / sim.cfg["wrap_seconds"] if sim.wrapping else 0},
                "stock": [[loc[0], loc[1], round(n / cpp, 2)] for loc, n in sim.stock.items()],
                "log": list(self.log),
            }

    def layout(self):
        wh = self.sim.wh
        return {"name": wh.name, "map": ["".join(row) for row in wh.grid],
                "roles": {role: {"color": rgb(colors[0]), "prefix": prefix}
                          for role, (_, prefix, colors) in ROLES.items()},
                "pickers": [r.name for r in self.sim.robots if r.role == "picker"],
                "settings": self.sim.cfg}

    # ---- what the browser can change ----------------------------------------
    def create_task(self, body):
        sim = self.sim
        robot = body.get("robot") or None
        n = body.get("orders")
        if robot and robot not in {r.name for r in sim.robots if r.role == "picker"}:
            return 400, {"error": f"{robot} is not a picker robot"}
        if n is not None and not (1 <= int(n) <= 10):
            return 400, {"error": "orders must be between 1 and 10"}
        with self.lock:
            task = sim.add_pick_task(int(n) if n else None, robot, bool(body.get("urgent")))
            if task is None:
                return 409, {"error": "no stock left in storage to pick"}
            self.say(f"Pick task #{task.id} created: {len(task.orders)} orders, {len(task.lines)} stops "
                     f"({robot or 'auto-assign'}{', urgent' if task.urgent else ''})")
            return 200, self.task_json(task)

    def cancel(self, body):
        with self.lock:
            if self.sim.cancel_task(int(body["id"])):
                self.say(f"Pick task #{body['id']} cancelled")
                return 200, {"ok": True}
        return 409, {"error": "only waiting tasks can be cancelled"}

    def command(self, body):
        robot = next((r for r in self.sim.robots if r.name == body.get("robot")), None)
        if robot is None:
            return 400, {"error": "unknown robot"}
        with self.lock:
            msg = self.sim.command(robot, body.get("action"))
            self.say(msg)
            return 200, {"message": msg}

    def settings(self, body):
        with self.lock:
            if "running" in body:
                self.running = bool(body["running"])
                self.say("Simulation " + ("resumed" if self.running else "paused"))
            if "speed" in body:
                self.speed = min(16.0, max(0.25, float(body["speed"])))
            if "auto" in body:
                self.sim.cfg["pick_task_every_s"] = self.auto_every if body["auto"] else None
                self.sim.next_task_at = self.sim.time
                self.say("Automatic pick tasks " + ("on" if body["auto"] else "off"))
            return 200, {"ok": True}


class Handler(SimpleHTTPRequestHandler):
    fleet = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC), **kwargs)

    def send_json(self, code, data):
        raw = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/api/state":
            return self.send_json(200, self.fleet.state())
        if self.path == "/api/layout":
            return self.send_json(200, self.fleet.layout())
        return super().do_GET()  # serve dashboard/index.html

    def do_POST(self):
        routes = {"/api/tasks": self.fleet.create_task, "/api/cancel": self.fleet.cancel,
                  "/api/command": self.fleet.command, "/api/settings": self.fleet.settings}
        if self.path not in routes:
            return self.send_json(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
            code, data = routes[self.path](body)
        except (ValueError, KeyError, TypeError) as e:
            code, data = 400, {"error": f"bad request: {e}"}
        self.send_json(code, data)

    def log_message(self, *args):  # keep the terminal quiet
        pass


def main(layout_path=DEFAULT_LAYOUT, open_browser=True):
    fleet = Fleet(layout_path)
    Handler.fleet = fleet
    threading.Thread(target=fleet.loop, daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    url = f"http://localhost:{PORT}"
    print(f"Fleet dashboard running at {url}  (press Ctrl+C to stop)")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    import sys
    main(*sys.argv[1:2])
