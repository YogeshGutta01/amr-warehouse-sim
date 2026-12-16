"""Step 3: the fleet manager dashboard.

Run:  python dashboard.py
It opens http://localhost:8000 in your browser.

How it fits together:

    browser (dashboard/index.html)            this file                sim.py
    -------------------------------    HTTP    ------------------    -----------
    asks "what's happening?" 5x/sec  ------->  GET  /api/state   -->  reads robots, orders
    you create a task                ------->  POST /api/orders  -->  sim.add_order(...)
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
from sim import Simulation

HOST, PORT = "127.0.0.1", 8000
DT = 0.05  # simulation step, seconds
STATIC = Path(__file__).parent / "dashboard"


class Fleet:
    """Owns the simulation and everything the dashboard can do to it."""

    def __init__(self, layout_path="warehouse.json"):
        self.sim = Simulation(Warehouse(layout_path))
        self.lock = threading.Lock()
        self.speed = 1.0
        self.running = True
        self.auto_interval = self.sim.order_interval
        self.log = deque(maxlen=40)
        self.seen_done = 0
        self.say("Fleet started with " + ", ".join(r.name for r in self.sim.robots))

    def say(self, text):
        self.log.appendleft({"t": round(self.sim.time, 1), "text": text})

    def loop(self):
        while True:
            start = time.perf_counter()
            with self.lock:
                if self.running:
                    steps = max(1, round(self.speed))  # fast-forward = more small steps
                    for _ in range(steps):
                        self.sim.step(DT * self.speed / steps)
                    for order in self.sim.done[self.seen_done:]:
                        self.say(f"Task #{order.id} delivered by {order.robot} "
                                 f"in {order.done - order.created:.0f}s")
                    self.seen_done = len(self.sim.done)
            time.sleep(max(0.0, DT - (time.perf_counter() - start)))

    # ---- what the browser reads -------------------------------------------
    def state(self):
        sim = self.sim
        with self.lock:
            robots = [{
                "name": r.name, "color": "#%02x%02x%02x" % r.color,
                "x": round(r.x, 3), "y": round(r.y, 3), "state": r.state,
                "battery": round(r.battery, 1), "paused": r.paused,
                "order": r.order.id if r.order else None,
                "path": ([list(r.next)] if r.next else []) + [list(c) for c in r.path],
                "distance": round(r.distance, 1),
                "done": sum(1 for o in sim.done if o.robot == r.name),
            } for r in sim.robots]
            orders = [self.order_json(o) for o in
                      list(sim.waiting) + sim.active + sim.done[-15:][::-1]]
            return {
                "time": round(sim.time, 1), "running": self.running, "speed": self.speed,
                "auto": bool(sim.order_interval), "stats": sim.stats(),
                "robots": robots, "orders": orders, "log": list(self.log),
            }

    def order_json(self, o):
        return {"id": o.id, "pickup": list(o.pickup), "drop": list(o.drop),
                "robot": o.robot, "requested": o.requested, "urgent": o.urgent,
                "status": o.status, "age": round((o.done or self.sim.time) - o.created, 1)}

    def layout(self):
        wh = self.sim.wh
        return {"name": wh.name, "map": ["".join(row) for row in wh.grid],
                "pickups": [list(c) for c in wh.rack_faces],
                "drops": [list(c) for c in wh.cells_of.get("P", [])]}

    # ---- what the browser can change ----------------------------------------
    def create_order(self, body):
        sim = self.sim
        pickup = tuple(body["pickup"]) if body.get("pickup") else None
        drop = tuple(body["drop"]) if body.get("drop") else None
        robot = body.get("robot") or None
        if pickup and pickup not in sim.pickups:
            return 400, {"error": "pickup must be an aisle cell next to a rack"}
        if drop and drop not in sim.wh.cells_of["P"]:
            return 400, {"error": "drop must be a pick station (P)"}
        if robot and robot not in {r.name for r in sim.robots}:
            return 400, {"error": f"no robot called {robot}"}
        with self.lock:
            order = sim.add_order(pickup, drop, robot, bool(body.get("urgent")))
            who = robot or "auto-assign"
            self.say(f"Task #{order.id} created ({who}{', urgent' if order.urgent else ''})")
            return 200, self.order_json(order)

    def cancel(self, body):
        with self.lock:
            if self.sim.cancel_order(int(body["id"])):
                self.say(f"Task #{body['id']} cancelled")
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
                self.sim.order_interval = self.auto_interval if body["auto"] else None
                self.sim.next_order_at = self.sim.time
                self.say("Automatic orders " + ("on" if body["auto"] else "off"))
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
        return super().do_GET()  # serve dashboard/index.html and friends

    def do_POST(self):
        routes = {"/api/orders": self.fleet.create_order, "/api/cancel": self.fleet.cancel,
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


def main(layout_path="warehouse.json", open_browser=True):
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
