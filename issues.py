"""Live issues (Step 11b): robot faults, who owns them, where they happen, and a replay.

A real fleet stops for reasons that have nothing to do with planning: someone presses an
E-stop, Wi-Fi drops in a corner of the building, a sensor is blocked, a pallet isn't
where the system thinks. The shift lead needs one list of what is wrong *now*, how long
each robot has been down, what to check, and who is on it.

  injected faults   E-stop, lost Wi-Fi, blocked sensor: the robot stops where it is.
                    Wi-Fi comes back by itself; the others need a person to release them.
                    Faults can be injected by hand or at random (fault_rate_per_robot_h).
  detected faults   stuck (not moving), no path to its goal, battery low with no charger,
                    no pallet found (from Step 10).

Every issue keeps the cell it happened at, so the map can show hotspots: the places where
robots keep getting stuck, lose Wi-Fi or hit E-stops. The robots' positions are also
recorded every 2 s for 3 hours, so the dashboard can replay the map.
"""
from collections import deque
from dataclasses import dataclass, field

TYPES = {
    "estop": dict(label="E-stop pressed", code="E101", severity="down", category="safety", injected=True,
                  check="Find out why the E-stop was pressed, make the area safe, then release the robot."),
    "wifi": dict(label="Lost Wi-Fi", code="N201", severity="down", category="network", injected=True,
                 check="The robot stopped because it lost the network. Check the access point near it."),
    "sensor": dict(label="Obstacle sensor blocked", code="S701", severity="down", category="hardware", injected=True,
                   check="Remove what is in front of the robot or clean its sensor, then release it."),
    "stuck": dict(label="Stuck (not moving)", code="T301", severity="down", category="traffic", injected=False,
                  check="Look for an obstacle or another robot blocking it."),
    "noplan": dict(label="No path to its goal", code="P401", severity="warning", category="map", injected=False,
                   check="Its route is blocked or closed. Check the paths around it."),
    "battery": dict(label="Battery low, no charger free", code="B601", severity="warning", category="charging",
                    injected=False, check="Free a charger or send the robot to charge by hand."),
    "load": dict(label="No pallet found", code="L501", severity="warning", category="inventory", injected=False,
                 check="Check whether the pallet is present and placed correctly, then clear the flag."),
}
OWNERS = ["", "Shift lead", "Maintenance", "Operations", "IT / network", "Inventory"]
STUCK_AFTER_S = 20
NOPLAN_AFTER_S = 15
BATTERY_AFTER_S = 30


@dataclass
class Issue:
    id: int
    robot: str
    kind: str
    cell: tuple
    place: str
    since: float
    ended: float = None
    status: str = "open"  # open, acknowledged, resolved
    owner: str = ""
    notes: list = field(default_factory=list)
    context: str = ""  # what the robot was doing
    auto_end: float = None  # Wi-Fi comes back by itself at this time

    def json(self, now):
        t = TYPES[self.kind]
        return {"id": self.id, "robot": self.robot, "kind": self.kind, "label": t["label"], "code": t["code"],
                "severity": t["severity"], "category": t["category"], "check": t["check"],
                "cell": list(self.cell), "place": self.place, "status": self.status, "owner": self.owner,
                "since": round(self.since), "for_s": round((self.ended or now) - self.since),
                "notes": self.notes[-5:], "context": self.context, "can_release": t["injected"] and not self.ended}


class Issues:
    def __init__(self, sim):
        self.sim = sim
        self.items = []  # every issue, newest last (resolved ones kept for hotspots)
        self.next_id = 1
        self.timers = {}  # (robot, kind) -> seconds the condition has held
        self.active = {}  # (robot, kind) -> the open issue
        self.track = deque(maxlen=5400)  # (time, [[name, x, y, issue kind or ""], ...]) every 2 s = 3 h
        self.last_track = -1e9

    # ---- opening and closing ---------------------------------------------------
    def open_for(self, robot, kind):
        return self.active.get((robot.name, kind))

    def near_place(self, cell):
        names = self.sim.names
        if tuple(cell) in names:
            return names[tuple(cell)]
        best = min(names, key=lambda c: abs(c[0] - cell[0]) + abs(c[1] - cell[1]), default=None)
        return f"near {names[best]}" if best else f"({cell[0]}, {cell[1]})"

    def open(self, robot, kind, cell=None):
        cur = self.open_for(robot, kind)
        if cur:
            return cur
        cell = tuple(cell or robot.at)
        task = self.sim.robot_task(robot)
        ctx = (f"{task['kind']} {task['from']} → {task['to']}, {robot.label}" if task else robot.label) + \
              f", battery {robot.battery:.0f}%"
        issue = Issue(self.next_id, robot.name, kind, cell, self.near_place(cell), self.sim.time, context=ctx)
        self.next_id += 1
        if TYPES[kind]["injected"]:
            robot.paused = True
            robot.fault = kind
            if kind == "wifi":
                issue.auto_end = self.sim.time + self.sim.rng.uniform(20, 90)
        self.items.append(issue)
        self.active[(robot.name, kind)] = issue
        if len(self.items) > 3000:
            self.items = self.items[-2000:] + [i for i in self.items[:-2000] if not i.ended]
            self.items.sort(key=lambda i: i.id)
        return issue

    def resolve(self, issue, note=None):
        if issue.ended:
            return False
        issue.ended, issue.status = self.sim.time, "resolved"
        self.active.pop((issue.robot, issue.kind), None)
        if note:
            issue.notes.append(note)
        robot = next((r for r in self.sim.robots if r.name == issue.robot), None)
        if robot is not None and TYPES[issue.kind]["injected"] and getattr(robot, "fault", None) == issue.kind:
            robot.fault = None
            robot.paused = False
        return True

    def inject(self, robot_name, kind):
        robot = next((r for r in self.sim.robots if r.name == robot_name), None)
        if robot is None or kind not in TYPES or not TYPES[kind]["injected"]:
            return None
        if getattr(robot, "fault", None):
            return None  # already down
        return self.open(robot, kind)

    def get(self, iid):
        return next((i for i in self.items if i.id == iid), None)

    # ---- every step -------------------------------------------------------------
    def update(self, dt):
        sim = self.sim
        rate = sim.cfg.get("fault_rate_per_robot_h", 0) or 0
        for r in sim.robots:
            if rate and not getattr(r, "fault", None) and not r.paused and sim.rng.random() < rate * dt / 3600:
                self.open(r, sim.rng.choice(["estop", "wifi", "wifi", "sensor"]))
            self.watch(r, "stuck", r.stuck > 0.5 and not r.paused, STUCK_AFTER_S, dt)
            stop = r.job.stop if r.job else None
            lost = (r.state == "job_go" and r.arrived and stop is not None and stop.cell is not None
                    and r.at != stop.cell and not r.paused)
            self.watch(r, "noplan", lost, NOPLAN_AFTER_S, dt)
            low = (r.battery < sim.cfg.get("charge_below", 20) and r.state not in ("charging", "to_charger")
                   and r.job is None)
            self.watch(r, "battery", low, BATTERY_AFTER_S, dt)
        for i in list(self.active.values()):  # Wi-Fi comes back; no-pallet issues end when the flag is cleared
            if i.auto_end and sim.time >= i.auto_end:
                self.resolve(i, "Wi-Fi back: the robot carried on by itself")
            elif i.kind == "load" and i.cell not in sim.flagged:
                self.resolve(i, "location flag cleared")
        # Step 10's no-pallet exceptions become issues too
        n = sim.count.get("no_pallet", 0)
        seen = getattr(self, "_n_load", 0)
        for ex in list(sim.exceptions)[len(sim.exceptions) - min(n - seen, len(sim.exceptions)):]:
            robot = next(r for r in sim.robots if r.name == ex["robot"])
            self.open(robot, "load", ex["cell"])
        self._n_load = n
        if sim.time - self.last_track >= 2:
            self.last_track = sim.time
            down = {i.robot: i.kind for i in self.active.values()}
            self.track.append((round(sim.time, 1), [[r.name, round(r.pose[0], 2), round(r.pose[1], 2),
                                                     down.get(r.name, "")] for r in sim.robots]))

    def watch(self, robot, kind, condition, after, dt):
        key = (robot.name, kind)
        if condition:
            self.timers[key] = self.timers.get(key, 0) + dt
            if self.timers[key] >= after:
                self.open(robot, kind)
        else:
            self.timers.pop(key, None)
            cur = self.open_for(robot, kind)
            if cur:
                self.resolve(cur, "cleared by itself")

    # ---- for the dashboard -----------------------------------------------------
    def json(self, closed=15):
        now = self.sim.time
        open_ = [i.json(now) for i in self.active.values()]
        done = [i.json(now) for i in reversed(self.items) if i.ended][:closed]
        down = {i["robot"] for i in open_ if i["severity"] == "down"}
        warn = {i["robot"] for i in open_ if i["severity"] == "warning"} - down
        status = {"down": len(down), "warning": len(warn),
                  "charging": sum(1 for r in self.sim.robots if r.state in ("charging", "to_charger")
                                  and r.name not in down | warn),
                  "busy": sum(1 for r in self.sim.robots if r.job and r.name not in down | warn),
                  "idle": sum(1 for r in self.sim.robots if not r.job and r.state not in ("charging", "to_charger")
                              and r.name not in down | warn)}
        return {"open": sorted(open_, key=lambda i: (i["severity"] != "down", -i["for_s"])), "closed": done,
                "status": status, "owners": OWNERS,
                "types": {k: {"label": v["label"], "injected": v["injected"], "severity": v["severity"]}
                          for k, v in TYPES.items()},
                "fault_rate": self.sim.cfg.get("fault_rate_per_robot_h", 0) or 0}

    def hotspots(self, hours=3):
        since = self.sim.time - hours * 3600
        spots, counts = {}, {}
        for i in self.items:
            if i.since < since:
                continue
            counts[i.kind] = counts.get(i.kind, 0) + 1
            key = (i.cell, i.kind)
            spots[key] = spots.get(key, 0) + 1
        return {"counts": counts, "spots": [[c[0], c[1], k, n] for (c, k), n in spots.items()]}

    def replay(self, ago):
        """Robot positions about `ago` seconds ago."""
        if not self.track:
            return None
        want = self.sim.time - ago
        snap = min(self.track, key=lambda s: abs(s[0] - want))
        return {"t": snap[0], "ago": round(self.sim.time - snap[0]), "robots": snap[1],
                "oldest": round(self.sim.time - self.track[0][0])}
