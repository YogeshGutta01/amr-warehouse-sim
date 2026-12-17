"""Shift manager (Step 11).

The simulation clock becomes a time of day: second 0 is the layout's "day_start"
(06:00 unless the layout says otherwise). The day is split into shifts, each with a
break. Every robot (AP, L and H bots) works every shift.

During a break the operators at the pick faces are away, so no new work starts:
each robot finishes the task it is on, then goes to a charger to top up. That makes
the break the fleet's charging window. Trucks still arrive and the docks fill.

When a shift ends, its KPIs are frozen into a shift report with the handover note the
shift manager wrote. The dashboard shows the live shift and the last reports.
"""
from dataclasses import dataclass, field

DEFAULT_SHIFTS = [
    {"name": "Morning", "start": "06:00", "end": "14:00", "break_start": "10:00", "break_min": 30},
    {"name": "Afternoon", "start": "14:00", "end": "22:00", "break_start": "18:00", "break_min": 30},
    {"name": "Night", "start": "22:00", "end": "06:00", "break_start": "02:00", "break_min": 30},
]
KPI_KEYS = ("received", "stored", "buffered", "orders_picked", "wrapped", "shipped", "empties", "no_pallet")


def minutes(hhmm):
    h, m = str(hhmm).split(":")
    h, m = int(h), int(m)
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(f"not a time of day: {hhmm}")
    return h * 60 + m


def hhmm(mins):
    mins = int(mins) % 1440
    return f"{mins // 60:02d}:{mins % 60:02d}"


def inside(t, start, end):
    """Is minute-of-day t in [start, end)? The range may wrap past midnight."""
    return start <= t < end if start < end else (t >= start or t < end)


@dataclass
class ShiftReport:
    name: str
    day: int
    started: float  # sim seconds
    ended: float = None
    counts: dict = field(default_factory=dict)
    tasks: int = 0
    busy_s: dict = field(default_factory=dict)  # robot -> seconds on a task
    charges: int = 0
    lowest_battery: float = 100.0
    note: str = ""


class ShiftManager:
    def __init__(self, sim, shifts=None, day_start=None):
        self.sim = sim
        self.day_start = minutes(day_start or sim.cfg.get("day_start", "06:00"))
        self.shifts = []
        self.set_shifts(shifts or sim.cfg.get("shifts") or DEFAULT_SHIFTS)
        self.forced_break = None  # sim second until which a break called by hand lasts
        self.reports = []  # finished shifts, newest last
        self.current = None
        self._base = {}
        self.start_shift()

    # ---- configuration --------------------------------------------------------
    def set_shifts(self, shifts):
        clean = []
        for s in shifts:
            st, en = minutes(s["start"]), minutes(s["end"])
            bs, bm = minutes(s.get("break_start") or s["start"]), max(0, int(s.get("break_min", 0)))
            if st == en:
                raise ValueError(f"shift {s['name']} starts and ends at the same time")
            if bm and not inside(bs, st, en):
                raise ValueError(f"the break of {s['name']} is outside the shift")
            clean.append({"name": str(s["name"])[:20] or "Shift", "start": hhmm(st), "end": hhmm(en),
                          "break_start": hhmm(bs), "break_min": bm})
        cover = sum((minutes(s["end"]) - minutes(s["start"])) % 1440 for s in clean)
        if cover > 1440:
            raise ValueError("shifts overlap")
        self.shifts = clean

    # ---- clock ----------------------------------------------------------------
    def clock(self, t=None):
        """Minute of the day (float) at sim second t."""
        return (self.day_start + (self.sim.time if t is None else t) / 60) % 1440

    def day(self, t=None):
        return int((self.day_start + (self.sim.time if t is None else t) / 60) // 1440) + 1

    def shift_at(self, mins):
        for s in self.shifts:
            if inside(mins, minutes(s["start"]), minutes(s["end"])):
                return s
        return None  # nobody on shift (a gap between shifts): the fleet rests

    def on_break(self):
        if self.forced_break is not None:
            if self.sim.time < self.forced_break:
                return True
            self.forced_break = None
        s = self.shift_at(self.clock())
        if s is None:
            return True  # no shift: same as a break
        if not s["break_min"]:
            return False
        bs = minutes(s["break_start"])
        return inside(self.clock(), bs, (bs + s["break_min"]) % 1440)

    def break_now(self, mins):
        """A break called by hand, from now, for this many minutes (0 ends it)."""
        self.forced_break = self.sim.time + mins * 60 if mins > 0 else None

    # ---- shifts starting and ending --------------------------------------------
    def start_shift(self):
        s = self.shift_at(self.clock())
        self.current = ShiftReport(s["name"] if s else "Off shift", self.day(), self.sim.time)
        self._base = {k: self.sim.count.get(k, 0) for k in KPI_KEYS}
        self._base["tasks"] = len(self.sim.done_tasks)
        self._base["charges"] = self.sim.charges
        self.current.busy_s = {r.name: 0.0 for r in self.sim.robots}

    def update(self, dt):
        cur = self.current
        for r in self.sim.robots:
            if r.job is not None:
                cur.busy_s[r.name] = cur.busy_s.get(r.name, 0.0) + dt
            cur.lowest_battery = min(cur.lowest_battery, r.battery)
        s = self.shift_at(self.clock())
        if (s["name"] if s else "Off shift") != cur.name:  # handover
            self.freeze(cur)
            cur.ended = self.sim.time
            self.reports.append(cur)
            self.reports = self.reports[-30:]
            self.start_shift()
            self.current.note = ""

    def freeze(self, rep):
        rep.counts = {k: self.sim.count.get(k, 0) - self._base[k] for k in KPI_KEYS}
        rep.tasks = len(self.sim.done_tasks) - self._base["tasks"]
        rep.charges = self.sim.charges - self._base["charges"]

    # ---- for the dashboard ----------------------------------------------------
    def report_json(self, rep, live=False):
        if live:
            self.freeze(rep)
        span = ((self.sim.time if live else rep.ended) - rep.started) or 1e-9
        hours = span / 3600
        roles = {}
        for r in self.sim.robots:
            roles.setdefault(r.role, []).append(rep.busy_s.get(r.name, 0.0) / span)
        c = rep.counts
        return {"name": rep.name, "day": rep.day, "from": hhmm(self.clock(rep.started)),
                "to": hhmm(self.clock(self.sim.time if live else rep.ended)), "live": live,
                "hours": round(hours, 2), **c, "pick_tasks": rep.tasks,
                "pick_tasks_per_h": round(rep.tasks / hours, 1) if hours > .05 else None,
                "orders_per_h": round(c["orders_picked"] / hours, 1) if hours > .05 else None,
                "stored_per_h": round(c["stored"] / hours, 1) if hours > .05 else None,
                "busy": {k: round(100 * sum(v) / len(v)) for k, v in roles.items()},
                "charges": rep.charges, "lowest_battery": round(rep.lowest_battery), "note": rep.note}

    def json(self):
        now = self.clock()
        s = self.shift_at(now)
        left = None
        if s:
            left = (minutes(s["end"]) - now) % 1440
        brk = None
        if s and s["break_min"]:
            bs = minutes(s["break_start"])
            brk = {"from": s["break_start"], "to": hhmm(bs + s["break_min"]),
                   "starts_in": round((bs - now) % 1440)}
        return {"clock": hhmm(now), "day": self.day(), "shift": s["name"] if s else None,
                "ends": s["end"] if s else None, "left_min": round(left) if left is not None else None,
                "on_break": self.on_break(), "forced_break": self.forced_break is not None,
                "break": brk, "shifts": self.shifts, "robots": len(self.sim.robots),
                "live": self.report_json(self.current, live=True),
                "reports": [self.report_json(r) for r in reversed(self.reports)][:8]}

    def to_csv(self):
        cols = ["day", "name", "from", "to", "hours", "received", "stored", "buffered", "pick_tasks", "orders_picked",
                "wrapped", "shipped", "empties", "no_pallet", "charges", "lowest_battery", "note"]
        rows = [self.report_json(r) for r in self.reports] + [self.report_json(self.current, live=True)]
        lines = [",".join(cols)]
        for r in rows:
            lines.append(",".join('"' + str(r.get(k, "")).replace('"', "'") + '"' if k == "note" else str(r.get(k, ""))
                                  for k in cols))
        return "\n".join(lines) + "\n"
