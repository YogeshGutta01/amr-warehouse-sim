"""The fleet server's API (Step 11b): one versioned HTTP API for everything that talks to the fleet.

A real AMR site has one central fleet server. The warehouse system (WMS), the manager's
dashboard, scripts and the robots themselves all talk to it, never to each other:

    WMS / ERP ──orders, tasks──►  FLEET SERVER  ──missions──►  robots
    dashboard ◄──state, events──  (this API)    ◄──position, battery, done──

This module is that API, served under /fleet/v1 by dashboard.py (or `python3 fleet_server.py`).
The robots are still simulated inside the server, but each one gets its work as a *mission*:
the list of steps a real robot controller would receive (drive to action point AP231, lift,
drive to AP977, drop), and the server pushes events as they happen.

    GET    /fleet/v1/status                     clock, shift, counts
    GET    /fleet/v1/robots                     every robot: position, battery, state, task
    GET    /fleet/v1/robots/{id}                one robot
    GET    /fleet/v1/robots/{id}/mission        the steps the server sent it
    POST   /fleet/v1/robots/{id}/commands       {"action": "pause" | "resume" | "charge" | "home"}
    GET    /fleet/v1/tasks                      pick tasks and hand-assigned tasks
    POST   /fleet/v1/tasks                      {"type": "pick", "orders": 3, "robot": "L-2", "urgent": true}
                                                {"type": "putaway" | "extract" | "wrap" | "unwrap",
                                                 "source": "IN3", "dest": "S0042", "robot": "AP-2"}
    GET    /fleet/v1/tasks/{id}                 one task (P12 = pick task, M5 = hand-assigned)
    DELETE /fleet/v1/tasks/{id}                 cancel a task that hasn't started
    GET    /fleet/v1/orders                     customer orders
    POST   /fleet/v1/orders                     {"items": "SKU-0042 x2, SKU-0107", "priority": "urgent"}
    GET    /fleet/v1/locations?q=S00&limit=50   every location: number, area, SKU, cases, pallet
    GET    /fleet/v1/events?since=0             events after this id (poll)
    GET    /fleet/v1/events/stream              the same, live (Server-Sent Events)

If the environment variable FLEET_API_KEY is set, every call needs the header X-API-Key.
"""
import json
import os
import time
from collections import deque
from urllib.parse import parse_qs, urlparse

PREFIX = "/fleet/v1"
API_KEY = os.environ.get("FLEET_API_KEY")


class Events:
    """Watches the simulation after each step and turns changes into numbered events."""

    def __init__(self):
        self.items = deque(maxlen=2000)
        self.next_id = 1
        self.missions = {}  # robot -> id(job) of the mission we last saw
        self.manual = {}  # hand task id -> last status
        self.n_ex = 0
        self.shift = None
        self.low = set()
        self.issues = {}  # issue id -> ended?

    def add(self, sim, kind, **data):
        self.items.append({"id": self.next_id, "t": round(sim.time, 1), "clock": sim.shifts.json()["clock"]
                           if hasattr(sim, "shifts") else None, "type": kind, **data})
        self.next_id += 1

    def poll(self, sim):
        for r in sim.robots:
            job = id(r.job) if r.job else None
            was = self.missions.get(r.name)
            if job != was:
                if was is not None:
                    self.add(sim, "mission_done", robot=r.name)
                if job is not None:
                    t = sim.robot_task(r)
                    self.add(sim, "mission_sent", robot=r.name, task=t["kind"], source=t["from"], dest=t["to"],
                             stops=t["stops"])
                self.missions[r.name] = job
            low = r.battery < sim.cfg.get("charge_below", 20)
            if low and r.name not in self.low:
                self.add(sim, "battery_low", robot=r.name, battery=round(r.battery))
            (self.low.add if low else self.low.discard)(r.name)
        for t in sim.manual.tasks:
            if self.manual.get(t.id) != t.status:
                self.manual[t.id] = t.status
                self.add(sim, "task_" + t.status, task=f"M{t.id}", robot=t.ran_on or t.robot, note=t.note)
        for i in list(sim.issues.active.values()) + [x for x in sim.issues.items[-20:] if x.ended]:
            if self.issues.get(i.id) != bool(i.ended):
                if i.id not in self.issues or i.ended:
                    self.add(sim, "issue_resolved" if i.ended else "issue_opened", issue=i.id, robot=i.robot,
                             kind=i.kind, place=i.place)
                self.issues[i.id] = bool(i.ended)
        n = sim.count.get("no_pallet", 0)
        for ex in list(sim.exceptions)[len(sim.exceptions) - min(n - self.n_ex, len(sim.exceptions)):]:
            self.add(sim, "no_pallet", robot=ex["robot"], place=ex["place"], task=ex["task"])
        self.n_ex = n
        shift = sim.shifts.current.name if hasattr(sim, "shifts") else None
        if shift != self.shift:
            if self.shift is not None:
                self.add(sim, "shift_change", ended=self.shift, started=shift)
            self.shift = shift

    def since(self, n):
        return [e for e in self.items if e["id"] > n]


ACTION_WORDS = (("lifting", "lift"), ("storing", "drop"), ("putting", "drop"), ("dropping", "drop"),
                ("parking", "drop"), ("stacking", "drop"), ("operator", "pick"), ("empty pallet", "take_empty"),
                ("loading", "drop"), ("unloading", "lift"))


def action_of(text):
    return next((a for w, a in ACTION_WORDS if w in text), text)


class FleetAPI:
    def __init__(self, fleet):
        self.fleet = fleet
        self.point_at = {}

    # ---- helpers ----------------------------------------------------------------
    @property
    def sim(self):
        return self.fleet.sim

    def point_of(self, cell):
        wh = self.sim.wh
        if getattr(self, "_wh", None) is not wh:
            self._wh = wh
            self.point_at = {tuple(p["cell"]): p["id"] for p in wh.points}
        return self.point_at.get(tuple(cell)) if cell else None

    def robot_json(self, r):
        sim = self.sim
        return {"id": r.name, "type": {"putaway": "AP", "picker": "L", "wrap": "H"}[r.role], "role": r.role,
                "position": {"row": round(r.pose[1], 2), "col": round(r.pose[0], 2), "cell": list(r.at),
                             "point": self.point_of(r.at), "place": sim.names.get(tuple(r.at))},
                "battery": round(r.battery, 1), "state": r.state, "status": r.label, "paused": r.paused,
                "carrying": None if r.carrying is None else {"pallet": r.carrying.id, "kind": r.carrying.kind,
                                                             "cases": r.carrying.cases},
                "task": sim.robot_task(r) and {k: v for k, v in sim.robot_task(r).items() if k != "cells"}}

    def mission_json(self, r):
        job = r.job
        if job is None:
            return {"robot": r.name, "mission": None, "status": r.label}
        steps, n = [], 0
        for i, s in enumerate(job.stops):
            place = self.sim.place_name(s.cell) if s.cell else "chosen on arrival"
            state = "done" if i < job.index else "active" if i == job.index else "pending"
            n += 1
            steps.append({"step": n, "action": "move", "place": place, "cell": list(s.cell) if s.cell else None,
                          "point": self.point_of(s.cell), "state": state if not (i == job.index and r.state == "job_work") else "done"})
            n += 1
            steps.append({"step": n, "action": action_of(s.working), "place": place, "seconds": s.seconds,
                          "state": "active" if i == job.index and r.state == "job_work" else
                          ("done" if i < job.index else "pending")})
        t = self.sim.robot_task(r)
        return {"robot": r.name, "mission": f"{r.name}:{id(job) % 100000}", "task": t["kind"],
                "source": t["from"], "dest": t["to"], "steps": steps}

    def pick_json(self, t):
        return {"id": f"P{t.id}", "type": "pick", "status": t.status, "robot": t.robot, "orders": t.orders,
                "stops": [self.sim.place_name(loc) for loc, _ in t.lines], "picked": t.picked,
                "urgent": t.urgent, "dest": self.sim.place_name(t.stp) if t.stp else None,
                "age_s": round((t.done or self.sim.time) - t.created)}

    def manual_json(self, t):
        j = self.sim.manual.json(t)
        return {"id": f"M{t.id}", "type": t.kind, "status": t.status, "robot": t.ran_on or t.robot,
                "source": j["source"], "dest": j["dest"], "note": t.note, "age_s": j["age"]}

    def all_tasks(self):
        sim = self.sim
        picks = list(sim.tasks) + list(sim.active_tasks) + sim.done_tasks[-30:]
        return [self.pick_json(t) for t in picks] + [self.manual_json(t) for t in sim.manual.tasks]

    def find_task(self, tid):
        tid = tid.upper()
        return next((t for t in self.all_tasks() if t["id"] == tid), None)

    def locations(self, q, limit):
        sim, out = self.sim, []
        cpp = sim.cfg["cases_per_pallet"]
        for loc, n in sim.stock.items():
            out.append({"place": sim.place_name(loc), "area": "storage", "sku": sim.book.sku_of.get(loc),
                        "cases": n, "full_cases": cpp, "empty_pallet": loc in sim.empties,
                        "flagged": loc in sim.flagged, "point": self.point_of(loc), "cell": list(loc)})
        for area, places in (("inbound", sim.docks), ("buffer", sim.buffer), ("pre-wrap", sim.prewrap),
                             ("post-wrap", sim.postwrap)):
            for c, p in places.items():
                out.append({"place": sim.place_name(c), "area": area, "pallet": p.id if p else None,
                            "cases": p.cases if p else 0, "flagged": c in sim.flagged,
                            "point": self.point_of(c), "cell": list(c)})
        if q:
            q = q.lower()
            out = [x for x in out if q in json.dumps(x).lower()]
        return {"count": len(out), "locations": out[:limit]}

    # ---- routing ----------------------------------------------------------------
    def handle(self, h, method):
        if API_KEY and h.headers.get("X-API-Key") != API_KEY:
            return h.send_json(401, {"error": "missing or wrong X-API-Key"})
        url = urlparse(h.path)
        parts = [p for p in url.path[len(PREFIX):].split("/") if p]
        query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        body = {}
        if method == "POST":
            try:
                length = int(h.headers.get("Content-Length", 0))
                body = json.loads(h.rfile.read(length) or b"{}")
            except ValueError:
                return h.send_json(400, {"error": "the body must be JSON"})
        if parts == ["events", "stream"] and method == "GET":
            return self.stream(h, int(query.get("since", 0)))
        try:
            code, data = self.route(method, parts, query, body)
        except (ValueError, KeyError, TypeError) as e:
            code, data = 400, {"error": f"bad request: {e}"}
        h.send_json(code, data)

    def route(self, method, parts, query, body):
        f, lock, sim = self.fleet, self.fleet.lock, self.sim
        robots = {r.name: r for r in sim.robots}
        if method == "GET" and parts == []:
            return 200, {"api": "fleet/v1", "docs": "see fleet_api.py", "endpoints": [
                "status", "robots", "robots/{id}", "robots/{id}/mission", "robots/{id}/commands",
                "tasks", "tasks/{id}", "orders", "locations", "events", "events/stream"]}
        if method == "GET" and parts == ["status"]:
            with lock:
                st, sh = sim.stats(), sim.shifts.json()
                return 200, {"time_s": round(sim.time, 1), "clock": sh["clock"], "day": sh["day"],
                             "shift": sh["shift"], "on_break": sh["on_break"], "running": f.running,
                             "layout": sim.wh.name, "robots": len(sim.robots),
                             "busy": sum(1 for r in sim.robots if r.job), "counts": dict(sim.count),
                             "pick_tasks_done": st["tasks_done"], "pick_tasks_waiting": st["tasks_waiting"]}
        if parts[:1] == ["robots"]:
            if method == "GET" and len(parts) == 1:
                with lock:
                    return 200, {"robots": [self.robot_json(r) for r in sim.robots]}
            r = robots.get(parts[1]) if len(parts) > 1 else None
            if r is None:
                return 404, {"error": "no such robot"}
            if method == "GET" and len(parts) == 2:
                with lock:
                    return 200, self.robot_json(r)
            if method == "GET" and parts[2:] == ["mission"]:
                with lock:
                    return 200, self.mission_json(r)
            if method == "POST" and parts[2:] == ["commands"]:
                return f.command({"robot": r.name, "action": body.get("action")})
        if parts[:1] == ["tasks"]:
            if method == "GET" and len(parts) == 1:
                with lock:
                    tasks = self.all_tasks()
                if query.get("status"):
                    tasks = [t for t in tasks if t["status"] == query["status"]]
                return 200, {"tasks": tasks}
            if method == "POST" and len(parts) == 1:
                kind = body.get("type")
                if kind == "pick":
                    code, data = f.create_task(body)
                    return code, ({"id": f"P{data['id']}", "type": "pick", **{k: v for k, v in data.items() if k != "id"}}
                                  if code == 200 else data)
                if kind in ("putaway", "extract", "wrap", "unwrap"):
                    code, data = f.assign({"kind": kind, "source": body.get("source"), "dest": body.get("dest"),
                                           "robot": body.get("robot"), "first": body.get("first")})
                    return code, ({"id": f"M{data['id']}", "type": kind, "status": data["status"],
                                   "source": data["source"], "dest": data["dest"], "robot": data["robot"]}
                                  if code == 200 else data)
                return 400, {"error": "type must be pick, putaway, extract, wrap or unwrap"}
            if len(parts) == 2:
                with lock:
                    t = self.find_task(parts[1])
                if t is None:
                    return 404, {"error": "no such task"}
                if method == "GET":
                    return 200, t
                if method == "DELETE":
                    n = int(t["id"][1:])
                    return f.cancel({"id": n}) if t["id"][0] == "P" else f.assign_cancel({"id": n})
        if parts == ["orders"]:
            if method == "GET":
                with lock:
                    orders = [o.json(sim.time) for o in list(sim.book.orders.values())[-int(query.get("limit", 200)):]]
                    return 200, {"summary": sim.book.summary(), "orders": orders}
            if method == "POST":
                return f.new_order(body)
        if method == "GET" and parts == ["locations"]:
            with lock:
                return 200, self.locations(query.get("q"), min(2000, int(query.get("limit", 100))))
        if method == "GET" and parts == ["issues"]:
            with lock:
                return 200, sim.issues.json(closed=50)
        if method == "GET" and parts == ["events"]:
            with lock:
                ev = f.events.since(int(query.get("since", 0)))
            return 200, {"events": ev[-500:], "last": ev[-1]["id"] if ev else int(query.get("since", 0))}
        return 404, {"error": "not found: see GET /fleet/v1 for the endpoints"}

    def stream(self, h, since):
        """Server-Sent Events: one 'data:' line of JSON per event, as they happen."""
        h.send_response(200)
        h.send_header("Content-Type", "text/event-stream")
        h.send_header("Cache-Control", "no-store")
        h.end_headers()
        last, beat = since, time.time()
        try:
            while True:
                with self.fleet.lock:
                    ev = self.fleet.events.since(last)
                for e in ev:
                    h.wfile.write(f"id: {e['id']}\ndata: {json.dumps(e)}\n\n".encode())
                    last = e["id"]
                if time.time() - beat > 15:  # keep the connection open through proxies
                    h.wfile.write(b": keep-alive\n\n")
                    beat = time.time()
                h.wfile.flush()
                time.sleep(0.5)
        except (BrokenPipeError, ConnectionResetError):
            pass
