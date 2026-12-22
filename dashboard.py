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
import os
import threading
import time
import webbrowser
from collections import deque
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from layout import Warehouse
from alerts import Monitor
import layout_tools
import pointmap
import fleet_api
from urllib.parse import parse_qs, urlparse
from ops import ROLES, OpsSimulation

HOST = os.environ.get("HOST", "127.0.0.1")  # HOST=0.0.0.0 opens it to other devices on your Wi-Fi
PORT = int(os.environ.get("PORT", 8000))
DT = 0.05  # simulation step, seconds
STATIC = Path(__file__).parent / "dashboard"
DEFAULT_LAYOUT = "layouts/big.json"  # 1000 locations (smaller: layouts/two-way.json, layouts/three-roles.json)


def rgb(c):
    return "#%02x%02x%02x" % c


def pallet_json(p):
    return None if p is None else {"id": p.id, "kind": p.kind, "cases": p.cases, "wrapped": p.wrapped}


class KPIHistory:
    """KPIs over time for the dashboard charts (Step 5).

    Every simulated second we note which robots are busy; every 10 seconds we
    store one point: rates over the last 10 minutes, how busy each robot type
    was, average battery, and how full each staging area is. Up to 2 hours.
    """
    EVERY = 10.0  # seconds of simulated time between points
    WINDOW = 600.0  # rates are measured over the last 10 minutes
    KEEP = 720  # points = 2 hours

    def __init__(self, sim):
        self.sim = sim
        self.points = deque(maxlen=self.KEEP)
        self.counts = deque()  # (time, orders picked, pallets wrapped) for the rolling rates
        self.busy = {}  # role -> [busy samples, samples]
        self.next_sample = self.next_point = 0.0

    def update(self):
        sim = self.sim
        if sim.time < self.next_sample:
            return
        self.next_sample = sim.time + 1.0
        for r in sim.robots:
            b = self.busy.setdefault(r.role, [0, 0])
            b[0] += r.job is not None  # working on a job (not idle, parking or charging)
            b[1] += 1
        if sim.time < self.next_point:
            return
        self.next_point = sim.time + self.EVERY
        self.counts.append((sim.time, sim.count["orders_picked"], sim.count["wrapped"]))
        while self.counts[0][0] < sim.time - self.WINDOW:
            self.counts.popleft()
        t0, o0, w0 = self.counts[0]
        span = max(sim.time - t0, 1.0)
        battery = {}
        for r in sim.robots:
            battery.setdefault(r.role, []).append(r.battery)
        full = lambda places: round(100 * sum(1 for p in places.values() if p) / max(1, len(places)), 1)
        self.points.append({
            "t": round(sim.time),
            "orders_h": round((sim.count["orders_picked"] - o0) * 3600 / span) if sim.time - t0 >= 60 else None,
            "wrapped_h": round((sim.count["wrapped"] - w0) * 3600 / span) if sim.time - t0 >= 60 else None,
            "util": {role: round(100 * b / max(1, n), 1) for role, (b, n) in self.busy.items()},
            "battery": {role: round(sum(v) / len(v), 1) for role, v in battery.items()},
            "occupancy": {"inbound": full(sim.docks), "buffer": full(sim.buffer),
                          "prewrap": full(sim.prewrap), "postwrap": full(sim.postwrap)},
        })
        self.busy = {}


class Fleet:
    """Owns the simulation and everything the dashboard can do to it."""

    def __init__(self, layout_path=DEFAULT_LAYOUT):
        self.lock = threading.Lock()
        self.start(layout_path)

    def start(self, layout_path):
        """(Re)start the fleet on a layout. The layout editor calls this too."""
        self.layout_path = layout_path
        self.sim = OpsSimulation(Warehouse(layout_path))
        self.speed = 1.0
        self.running = True
        self.auto_every = self.sim.cfg["pick_task_every_s"]
        self.log = deque(maxlen=60)
        self.history = KPIHistory(self.sim)
        self.monitor = Monitor(self.sim)
        self.seen = dict(self.sim.count, tasks=0)
        old = getattr(self, "events", None)  # fleet API events (Step 11b): ids keep counting across restarts
        self.events = fleet_api.Events()
        if old:
            self.events.items, self.events.next_id = old.items, old.next_id
        by_role = {}
        for r in self.sim.robots:
            by_role.setdefault(r.role, []).append(r.name)
        self.say("Fleet started: " + ", ".join(f"{len(v)} {k}" for k, v in by_role.items())
                 + f" on {Path(layout_path).name}")

    def load_layout(self, body):
        file = Path(str(body.get("file", ""))).name
        path = layout_tools.LAYOUTS / file
        if not path.exists() or layout_tools.check(layout_tools.load(file))["errors"]:
            return 400, {"error": "that layout can't run (open it in the editor to see why)"}
        with self.lock:
            self.start(str(path))
        return 200, {"ok": True}

    def say(self, text):
        self.log.appendleft({"t": round(self.sim.time, 1), "text": text})

    def watch(self):
        """Turn changes in the simulation into lines in the activity log."""
        sim, c = self.sim, self.sim.count
        for task in sim.done_tasks[self.seen["tasks"]:]:
            self.say(f"Pick task #{task.id} ({len(task.orders)} orders) dropped on pre-wrap STP "
                     f"by {task.robot} in {task.done - task.created:.0f}s")
        self.seen["tasks"] = len(sim.done_tasks)
        n_ex = c.get("no_pallet", 0)
        for ex in list(sim.exceptions)[len(sim.exceptions) - min(n_ex - self.seen.get("no_pallet", 0), len(sim.exceptions)):]:
            self.say(f"⚠ {ex['robot']} found no pallet at {ex['place']}: {ex['task']} task ended, location flagged")
        self.seen["no_pallet"] = n_ex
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
                        self.history.update()
                        self.monitor.update()
                    self.watch()
                    self.events.poll(self.sim)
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
                "home": list(r.home), "park": "P-" + r.name,  # its own parking spot
                "task": sim.robot_task(r),  # Step 10: source -> destination of the current job
            } for r in sim.robots]
            tasks = list(sim.tasks) + sim.active_tasks + sim.done_tasks[-12:][::-1]
            cpp = sim.cfg["cases_per_pallet"]
            return {
                "time": round(sim.time, 1), "running": self.running, "speed": self.speed,
                "auto": bool(sim.cfg["pick_task_every_s"]), "stats": sim.stats(),
                "charge_below": sim.cfg["charge_below"],
                "shifts": sim.shifts.json(),
                "issues": sim.issues.json(),  # Step 11b: live issues  # Step 11: clock, shift, break, KPIs per shift
                "truck_every": sim.cfg.get("truck_every_s") or 0,
                "next_truck_in": round(sim.next_truck_at - sim.time) if sim.cfg.get("truck_every_s") else None,
                "robots": robots, "tasks": [self.task_json(t) for t in tasks],
                "docks": [[list(c), pallet_json(p)] for c, p in sim.docks.items()],
                "buffer": [[list(c), pallet_json(p)] for c, p in sim.buffer.items()],
                "prewrap": [[list(c), pallet_json(p)] for c, p in sim.prewrap.items()],
                "postwrap": [[list(c), pallet_json(p)] for c, p in sim.postwrap.items()],
                "wrappers": [{"name": w.name, "in_cell": list(w.infeed_cell), "out_cell": list(w.outfeed_cell),
                              "infeed": pallet_json(w.infeed), "outfeed": pallet_json(w.outfeed),
                              "wrapping": pallet_json(w.wrapping[0]) if w.wrapping else None,
                              "progress": 1 - w.wrapping[1] / sim.cfg["wrap_seconds"] if w.wrapping else 0}
                             for w in sim.wrappers],
                "stock": [[loc[0], loc[1], round(n / cpp, 2)] for loc, n in sim.stock.items()],
                "cases_per_pallet": cpp, "reserved": [[l[0], l[1], n] for l, n in sim.reserved.items() if n],
                "log": list(self.log),
                "layout_file": Path(self.layout_path).name,
                "alerts": self.monitor.alerts(),
                "manual": [sim.manual.json(t) for t in sim.manual.tasks],  # hand-assigned tasks (Step 7)
                "palomat": {"cell": list(sim.palomat) if sim.palomat else None, "stock": sim.palomat_stock,
                            "capacity": sim.cfg["palomat_capacity"],
                            "drops": [[list(c), n] for c, n in sim.drops.items()], "stack": sim.cfg["empty_stack"],
                            "empties": [list(c) for c in sim.empties],
                            "extract": self.extract_json()},  # Step 8
                "claimed": sorted(sim.place_name(c) for c in sim.claimed),  # places a robot is on its way to
                # Step 10: places where a robot found no pallet, and the last exceptions
                "flagged": [{**f, "cell": list(f["cell"]), "age": round(sim.time - f["time"])} for f in sim.flagged.values()],
                "exceptions": [{**f, "cell": list(f["cell"]), "age": round(sim.time - f["time"])}
                               for f in reversed(sim.exceptions)][:10],
            }

    def extract_json(self):
        """Every empty pallet in storage, and the extraction task for it (Step 8)."""
        sim, out = self.sim, []
        manual = {t.source: t for t in sim.manual.tasks if t.kind == "extract" and t.status == "waiting"}
        for loc in sorted(sim.empties | set(sim.extractions), key=lambda c: sim.empty_since.get(c, 0)):
            ex, m = sim.extractions.get(loc), manual.get(loc)
            status = ex["status"] if ex else ("assigned, waiting for " + (m.robot or "a free AP bot")) if m \
                else "waiting for a free AP bot"
            out.append({"loc": sim.place_name(loc), "cell": list(loc), "age": round(sim.time - sim.empty_since.get(loc, sim.time)),
                        "status": status, "robot": ex["robot"] if ex else (m.robot if m else None),
                        "drop": sim.place_name(ex["drop"]) if ex else None, "manual": bool(m or (ex and ex["manual"])),
                        "can_assign": not ex and not m})
        done = [{"loc": sim.place_name(e["loc"]), "robot": e["robot"], "drop": sim.place_name(e["drop"]),
                 "took": round(e["done"] - e["found"]), "ago": round(sim.time - e["done"]), "manual": e["manual"]}
                for e in reversed(sim.extracted)]
        return {"open": out, "done": done[:8]}

    def layout(self):
        wh = self.sim.wh
        return {"name": wh.name, "file": Path(self.layout_path).name, "map": ["".join(row) for row in wh.grid],
                "roles": {role: {"color": rgb(colors[0]), "prefix": prefix}
                          for role, (_, prefix, colors) in ROLES.items()},
                "pickers": [r.name for r in self.sim.robots if r.role == "picker"],
                "points": self.sim.wh.points, "paths": self.sim.wh.paths,  # Step 9: LM/AP point map
                "route_on_points": self.sim.wh.allowed is not None,
                "names": {f"{c[0]},{c[1]}": n for c, n in self.sim.names.items()},
                "sku": {f"{c[0]},{c[1]}": s for c, s in self.sim.book.sku_of.items()},  # what each location holds
                "settings": self.sim.cfg}

    # ---- what the browser can change ----------------------------------------
    def create_task(self, body):
        sim = self.sim
        robot = body.get("robot") or None
        n = body.get("orders")
        if robot and robot not in {r.name for r in sim.robots if r.role == "picker"}:
            return 400, {"error": f"{robot} is not a L bot"}
        if n is not None and not (1 <= int(n) <= 10):
            return 400, {"error": "orders must be between 1 and 10"}
        with self.lock:
            task = sim.add_pick_task(int(n) if n else None, robot, bool(body.get("urgent")))
            if task is None:
                return 409, {"error": "no stock left in storage to pick"}
            self.say(f"Pick task #{task.id} created: {len(task.orders)} orders, {len(task.lines)} stops "
                     f"({robot or 'auto-assign'}{', urgent' if task.urgent else ''})")
            return 200, self.task_json(task)

    def import_orders(self, body):
        with self.lock:
            added, problems = self.sim.book.import_csv(body.get("csv", ""))
            self.say(f"Imported {len(added)} orders" + (f" ({len(problems)} problems)" if problems else ""))
            return 200, {"added": [o.id for o in added], "problems": problems}

    def new_order(self, body):
        """One order typed into the dashboard: items like "SKU-0042 x2, SKU-0107"."""
        lines = []
        for part in str(body.get("items", "")).replace(";", ",").split(","):
            if not part.strip():
                continue
            sku, _, qty = part.strip().upper().partition("X")
            lines.append((sku.strip(), int(qty) if qty.strip() else 1))
        if not lines:
            return 400, {"error": "add at least one item, e.g. SKU-0042 x2"}
        due = body.get("due_min")
        with self.lock:
            try:
                order = self.sim.book.add(lines, body.get("customer", ""), body.get("priority", "normal"),
                                          float(due) * 60 if due else None)
            except ValueError as e:
                return 400, {"error": str(e)}
            self.say(f"Order {order.id} added ({order.priority}, {len(lines)} items)")
            return 200, order.json(self.sim.time)

    def order_assign(self, body):
        robot = body.get("robot") or None
        if robot and robot not in {r.name for r in self.sim.robots if r.role == "picker"}:
            return 400, {"error": f"{robot} is not a L bot"}
        with self.lock:
            try:
                task = self.sim.book.assign(body.get("id"), robot)
            except ValueError as e:
                return 409, {"error": str(e)}
            self.say(f"Order {body.get('id')} assigned to {robot or 'the next free picker'} (pick task #{task.id})")
            return 200, self.task_json(task)

    def cell_of(self, text):
        """A place from the browser: its short name (IN3, BUF12, PRE5, S0042) or [row, col]."""
        if text in (None, "", "auto"):
            return None
        if isinstance(text, list):
            return tuple(text)
        name = str(text).strip().upper()
        for cell, n in self.sim.names.items():
            if n.upper() == name:
                return cell
        raise ValueError(f"no place called {text}")

    def assign(self, body):
        with self.lock:
            try:
                task = self.sim.manual.add(body.get("kind"), self.cell_of(body.get("source")),
                                           self.cell_of(body.get("dest")), body.get("robot") or None,
                                           first=bool(body.get("first")))
            except ValueError as e:
                return 400, {"error": str(e)}
            j = self.sim.manual.json(task)
            self.say(f"Assigned: {j['what']} {j['source']} → {j['dest']} ({task.robot or 'any free robot'})")
            return 200, j

    def generate_points(self, body):
        """A point map for the editor's grid; action points get the simulator's location numbers."""
        with self.lock:
            same = ["".join(r) for r in self.sim.wh.grid] == body["map"]
            names = dict(self.sim.names) if same else None
        points, paths = pointmap.generate(body["map"], names)
        return 200, {"points": points, "paths": paths}

    # ---- live issues (Step 11b) ----
    def issue_inject(self, body):
        with self.lock:
            issue = self.sim.issues.inject(body.get("robot"), body.get("kind"))
            if issue is None:
                return 409, {"error": "that robot already has a fault, or the fault type is unknown"}
            self.say(f"⚠ {issue.robot}: {self.sim.issues.json()['types'][issue.kind]['label']} (test fault)")
        return 200, {"ok": True, "id": issue.id}

    def issue_update(self, body):
        with self.lock:
            iss = self.sim.issues
            issue = iss.get(int(body["id"]))
            if issue is None:
                return 404, {"error": "no such issue"}
            act = body.get("action")
            if act == "ack" and not issue.ended:
                issue.status = "acknowledged"
                issue.notes.append(f"acknowledged at {self.sim.shifts.json()['clock']}")
            elif act == "resolve":
                iss.resolve(issue, body.get("note") or f"released by hand at {self.sim.shifts.json()['clock']}")
                self.say(f"{issue.robot}: issue #{issue.id} resolved")
            elif act == "owner":
                issue.owner = str(body.get("owner", ""))[:40]
            elif act == "note" and body.get("note"):
                issue.notes.append(str(body["note"])[:200])
            else:
                return 400, {"error": "action must be ack, resolve, owner or note"}
        return 200, {"ok": True}

    def issue_rate(self, body):
        with self.lock:
            self.sim.cfg["fault_rate_per_robot_h"] = max(0.0, min(20.0, float(body.get("rate", 0))))
        return 200, {"ok": True}

    # ---- shift manager (Step 11) ----
    def shifts_set(self, body):
        with self.lock:
            self.sim.shifts.set_shifts(body["shifts"])
            self.say("Shift plan changed: " + ", ".join(f"{s['name']} {s['start']}-{s['end']}" for s in self.sim.shifts.shifts))
        return 200, {"ok": True}

    def shifts_break(self, body):
        with self.lock:
            mins = max(0, min(120, int(body.get("minutes", 15))))
            self.sim.shifts.break_now(mins)
            self.say(f"Break called for {mins} min: robots finish their task, then charge" if mins else "Break ended by hand")
        return 200, {"ok": True}

    def shifts_note(self, body):
        with self.lock:
            self.sim.shifts.current.note = str(body.get("note", ""))[:500]
        return 200, {"ok": True}

    def pallet_remove(self, body):
        """Take a pallet away by hand, to test what a robot does when it isn't there (Step 10)."""
        with self.lock:
            cell = self.cell_of(body.get("place"))
            ok = cell is not None and self.sim.remove_pallet(cell)
            if ok:
                self.say(f"Pallet removed by hand from {self.sim.place_name(cell)}")
        return (200, {"ok": True}) if ok else (409, {"error": "there is no pallet there that can be removed (or a robot is lifting it right now)"})

    def flag_clear(self, body):
        with self.lock:
            cell = self.cell_of(body.get("place"))
            ok = cell is not None and self.sim.clear_flag(cell)
        return (200, {"ok": True}) if ok else (409, {"error": "that place has no flag"})

    def assign_cancel(self, body):
        with self.lock:
            ok = self.sim.manual.cancel(int(body["id"]))
        return (200, {"ok": True}) if ok else (409, {"error": "only a waiting task can be removed"})

    def assign_move(self, body):
        with self.lock:
            ok = self.sim.manual.move(int(body["id"]), -1 if body.get("up") else 1)
        return (200, {"ok": True}) if ok else (409, {"error": "can't move it further"})

    def assign_pick(self, body):
        robot = body.get("robot") or None
        if robot and robot not in {r.name for r in self.sim.robots if r.role == "picker"}:
            return 400, {"error": f"{robot} is not a L bot"}
        with self.lock:
            try:
                self.sim.assign_pick_task(int(body["id"]), robot)
            except ValueError as e:
                return 409, {"error": str(e)}
            self.say(f"Pick task #{body['id']} assigned to {robot or 'any picker'}")
            return 200, {"ok": True}

    def order_priority(self, body):
        with self.lock:
            ok = self.sim.book.set_priority(body.get("id"), body.get("priority"))
        return (200, {"ok": True}) if ok else (400, {"error": "unknown order or priority"})

    def order_cancel(self, body):
        with self.lock:
            ok = self.sim.book.cancel(body.get("id"))
        return (200, {"ok": True}) if ok else (409, {"error": "only waiting orders can be cancelled"})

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
            if "truck_every" in body:  # seconds between trucks, 0 = no trucks
                every = max(0, int(body["truck_every"]))
                self.sim.cfg["truck_every_s"] = every
                self.sim.next_truck_at = self.sim.time + every
                self.say(f"Inbound trucks every {every // 60} min" if every else "Inbound trucks off")
            if "charge_below" in body:  # battery % below which a robot charges after its task
                self.sim.cfg["charge_below"] = min(90, max(5, float(body["charge_below"])))
                self.say(f"Robots now go to charge after their task when the battery is below {self.sim.cfg['charge_below']:g}%")
            if body.get("fill_buffer"):
                n = self.sim.fill_buffer(1.0)
                self.say(f"Buffer filled: {n} pallets added" if n else "The buffer is already full")
            if body.get("truck_now"):
                n = self.sim.truck_arrives()
                self.say(f"Truck arrived now with {n} pallets")
            return 200, {"ok": True}


class Handler(SimpleHTTPRequestHandler):
    fleet = None
    _api = None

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
        if self.path.startswith(fleet_api.PREFIX):  # the fleet server's API (Step 11b)
            return self.api.handle(self, "GET")
        if self.path == "/api/state":
            return self.send_json(200, self.fleet.state())
        if self.path == "/api/layout":
            return self.send_json(200, self.fleet.layout())
        if self.path == "/api/layouts":
            return self.send_json(200, layout_tools.list_layouts())
        if self.path.startswith("/api/layoutfile?file="):
            try:
                return self.send_json(200, layout_tools.load(self.path.split("=", 1)[1]))
            except (OSError, ValueError):
                return self.send_json(404, {"error": "no such layout"})
        if self.path == "/api/orders":  # order management (Step 6)
            with self.fleet.lock:
                sim = self.fleet.sim
                return self.send_json(200, {"summary": sim.book.summary(),
                                            "orders": [o.json(sim.time) for o in list(sim.book.orders.values())[-300:]]})
        if self.path == "/api/orders.csv":
            with self.fleet.lock:
                raw = self.fleet.sim.book.to_csv().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/csv")
            self.send_header("Content-Disposition", "attachment; filename=orders.csv")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            return self.wfile.write(raw)
        if self.path == "/api/shifts.csv":
            with self.fleet.lock:
                raw = self.fleet.sim.shifts.to_csv().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/csv")
            self.send_header("Content-Disposition", "attachment; filename=shift-reports.csv")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            return self.wfile.write(raw)
        if self.path.startswith("/api/hotspots"):
            hours = float(parse_qs(urlparse(self.path).query).get("hours", ["3"])[0])
            with self.fleet.lock:
                return self.send_json(200, self.fleet.sim.issues.hotspots(hours))
        if self.path.startswith("/api/replay"):
            ago = float(parse_qs(urlparse(self.path).query).get("ago", ["0"])[0])
            with self.fleet.lock:
                return self.send_json(200, self.fleet.sim.issues.replay(ago))
        if self.path == "/api/heatmap":
            with self.fleet.lock:
                return self.send_json(200, self.fleet.monitor.heatmap())
        if self.path == "/api/history":
            with self.fleet.lock:
                return self.send_json(200, list(self.fleet.history.points))
        return super().do_GET()  # serve dashboard/index.html

    def do_DELETE(self):
        if self.path.startswith(fleet_api.PREFIX):
            return self.api.handle(self, "DELETE")
        self.send_json(404, {"error": "not found"})

    @property
    def api(self):
        if Handler._api is None or Handler._api.fleet is not self.fleet:
            Handler._api = fleet_api.FleetAPI(self.fleet)
        return Handler._api

    def do_POST(self):
        if self.path.startswith(fleet_api.PREFIX):
            return self.api.handle(self, "POST")
        routes = {"/api/tasks": self.fleet.create_task, "/api/cancel": self.fleet.cancel,
                  "/api/command": self.fleet.command, "/api/settings": self.fleet.settings,
                  # layout editor (Step 6)
                  "/api/check": lambda b: (200, layout_tools.check(b)),
                  "/api/save": lambda b: (200, layout_tools.save(b.get("file"), b.get("layout", {}))),
                  "/api/compare": lambda b: (200, layout_tools.compare(b.get("files", []),
                                                                     min(60, int(b.get("minutes", 20))))),
                  "/api/load": self.fleet.load_layout,
                  "/api/points/generate": self.fleet.generate_points,
                  "/api/orders/import": self.fleet.import_orders,
                  "/api/orders/priority": self.fleet.order_priority,
                  "/api/orders/cancel": self.fleet.order_cancel,
                  "/api/orders/new": self.fleet.new_order,
                  "/api/orders/assign": self.fleet.order_assign,
                  # assigning tasks by hand (Step 7)
                  "/api/assign": self.fleet.assign,
                  "/api/assign/cancel": self.fleet.assign_cancel,
                  "/api/assign/move": self.fleet.assign_move,
                  "/api/assign/pick": self.fleet.assign_pick,
                  # exceptions (Step 10)
                  "/api/pallet/remove": self.fleet.pallet_remove,
                  "/api/flag/clear": self.fleet.flag_clear,
                  # shift manager (Step 11)
                  "/api/shifts": self.fleet.shifts_set,
                  "/api/shifts/break": self.fleet.shifts_break,
                  "/api/shifts/note": self.fleet.shifts_note,
                  # live issues (Step 11b)
                  "/api/issues/inject": self.fleet.issue_inject,
                  "/api/issues/update": self.fleet.issue_update,
                  "/api/issues/rate": self.fleet.issue_rate}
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
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        print(f"Port {PORT} is already in use: the fleet server is probably running already.\n"
              f"Open http://localhost:{PORT} in your browser, or stop the other one first with:\n"
              f"  kill $(lsof -ti :{PORT})")
        raise SystemExit(1)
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
