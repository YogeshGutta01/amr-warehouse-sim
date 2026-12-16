"""Alerts and bottlenecks for the fleet manager (Step 6, feature A).

A fleet manager can't watch 20 robots at once. This module watches for them:

  * staging areas that are full (pre-wrap STPs, post-wrap STPs, inbound, buffer, storage)
  * robots with low batteries, robots that are blocked, robots idle for a long time
  * robot types that are busy almost all the time (the bottleneck)
  * aisles where robots keep waiting for each other (congestion)

It also keeps a traffic heatmap: for every cell, how many seconds robots spent
there while driving ("visits") and how many of those seconds they were waiting
for another robot to move ("waiting").
"""
from collections import deque

CRITICAL, WARNING, INFO = "critical", "warning", "info"

LOW_BATTERY_WARN = 25  # %
LOW_BATTERY_CRIT = 12
BLOCKED_S = 15  # a robot waiting this long in one cell gets an alert
IDLE_S = 300  # a robot idle this long: maybe the fleet has too many of that type
BUSY_PCT = 90  # a robot type busy more than this (last 10 min) is the bottleneck
CONGESTION_WINDOW = 300  # seconds of waiting history used for congestion alerts
CONGESTION_S = 40  # waiting seconds in one 3x3 area within the window = congested


class Monitor:
    def __init__(self, sim):
        self.sim = sim
        self.visits = {}  # cell -> seconds a robot was there
        self.waiting = {}  # cell -> seconds a robot was waiting there
        self.recent_waits = deque()  # (time, cell): waits in the last CONGESTION_WINDOW seconds
        self.last_pos = {}  # robot -> cell one second ago
        self.still_for = {}  # robot -> seconds it has wanted to move but hasn't
        self.idle_for = {}  # robot -> seconds with no job
        self.busy = {}  # role -> deque of 1/0 samples, last 10 minutes
        self.next_sample = 0.0

    def update(self):
        """Call after every simulation step; samples once per simulated second."""
        sim = self.sim
        if sim.time < self.next_sample:
            return
        self.next_sample = sim.time + 1.0
        for r in sim.robots:
            cell = r.at
            wants_to_move = r.next is not None or bool(r.path)
            moved = self.last_pos.get(r.name) != cell
            if wants_to_move or moved:  # traffic = robots on the move, not parked or working
                self.visits[cell] = self.visits.get(cell, 0) + 1
            if wants_to_move and not moved:
                self.still_for[r.name] = self.still_for.get(r.name, 0) + 1
                self.waiting[cell] = self.waiting.get(cell, 0) + 1
                self.recent_waits.append((sim.time, cell))
            else:
                self.still_for[r.name] = 0
            self.last_pos[r.name] = cell
            self.idle_for[r.name] = 0 if r.job else self.idle_for.get(r.name, 0) + 1
            self.busy.setdefault(r.role, deque(maxlen=600 * 9)).append(1 if r.job else 0)
        while self.recent_waits and self.recent_waits[0][0] < sim.time - CONGESTION_WINDOW:
            self.recent_waits.popleft()

    def heatmap(self):
        return {"visits": [[c[0], c[1], n] for c, n in self.visits.items()],
                "waiting": [[c[0], c[1], n] for c, n in self.waiting.items()]}

    def alerts(self):
        """The list of things the manager should look at now, most serious first."""
        sim, out = self.sim, []

        def add(level, text, cell=None):
            out.append({"level": level, "text": text, "cell": list(cell) if cell else None})

        def full(places):
            return sum(1 for p in places.values() if p), len(places)

        # Step 10: a robot found no pallet where it was sent
        for ex in list(getattr(sim, "flagged", {}).values())[-5:]:
            ago = round((sim.time - ex["time"]) / 60)
            add(WARNING, f"No pallet found at {ex['place']}: {ex['robot']} ended its {ex['task']} task and took "
                         f"the next one ({ago} min ago). Check the location, then clear the flag.", ex["cell"])

        # staging areas
        n, total = full(sim.prewrap)
        if total and n == total:
            add(CRITICAL, f"All {total} pre-wrap STPs are full: pickers can't drop pallets. "
                          "The wrap side is the bottleneck.")
        elif total and n >= 0.8 * total:
            add(WARNING, f"Pre-wrap STPs {n}/{total} full: the wrapper is falling behind.")
        n, total = full(sim.postwrap)
        if total and n == total:
            add(CRITICAL, f"All {total} post-wrap STPs are full: the wrapper outfeed will block.")
        n, total = full(sim.docks)
        if total and n == total and sim.inbound_waiting:
            add(WARNING, f"Inbound locations full, {sim.inbound_waiting} pallets still on the truck: "
                         "putaway can't keep up.")
        n, total = full(sim.buffer)
        room = len(sim.empty_locations()) if n else 0
        if total and n >= 0.8 * total:
            add(WARNING, f"Buffer {n}/{total} full: " + (f"AP bots are moving them to {room} empty storage locations."
                                                       if room else "storage has no room."))
        elif n:
            add(INFO, f"{n} pallets in the buffer: " + (f"AP bots are moving them to {room} empty storage locations."
                                                       if room else "storage is full."))
        if getattr(sim, "palomat", None):  # Step 8
            if sim.palomat_stock == 0:
                add(CRITICAL, "The palomat is out of empty pallets: pickers can't start pick tasks.", sim.palomat)
            elif sim.palomat_stock <= 3 and not any(sim.drops.values()):
                add(WARNING, f"Palomat has only {sim.palomat_stock} empty pallets and the empty-pallet drops are empty.", sim.palomat)
            if sim.drops and all(n >= sim.cfg["empty_stack"] for n in sim.drops.values()) and sim.empties:
                add(WARNING, f"Empty-pallet drops are full: {len(sim.empties)} empty pallets wait in storage, "
                             "blocking those locations.")
        stored = sum(1 for v in sim.stock.values() if v)
        if stored >= 0.95 * len(sim.stock):
            add(WARNING, f"Storage {100 * stored // len(sim.stock)}% full: new pallets go to the buffer.")
        # no pre-wrap STP is free for a new task (full, or promised to a picker already on its way)
        free_stps = sum(1 for c, p in sim.prewrap.items() if p is None and c not in sim.claimed)
        pre_full = sum(1 for t in sim.active_tasks if t.stp is None) >= free_stps
        if len(sim.tasks) >= 10:
            why = (" They are held back because no pre-wrap STP is free." if pre_full
                   else " Add pickers or speed up picking.")
            add(WARNING, f"{len(sim.tasks)} pick tasks waiting." + why)

        # robots
        for r in sim.robots:
            if r.battery < LOW_BATTERY_CRIT:
                add(CRITICAL, f"{r.name} battery {r.battery:.0f}%.", r.at)
            elif r.battery < LOW_BATTERY_WARN and r.state not in ("charging", "to_charger"):
                add(WARNING, f"{r.name} battery {r.battery:.0f}% and not charging.", r.at)
            if self.still_for.get(r.name, 0) >= BLOCKED_S:
                add(WARNING, f"{r.name} blocked for {self.still_for[r.name]}s at row {r.at[0]}, col {r.at[1]}.", r.at)

        # robots idle for a long time, grouped by type
        for role in {r.role for r in sim.robots}:
            idle = [r.name for r in sim.robots if r.role == role and not r.paused
                    and self.idle_for.get(r.name, 0) >= IDLE_S]
            if idle:
                why = " (waiting for a free pre-wrap STP)" if role == "picker" and pre_full and sim.tasks else \
                      f": you may have more {role} robots than you need"
                add(INFO, f"{len(idle)} {role} robot{'s' * (len(idle) > 1)} idle for 5+ min ({', '.join(idle)}){why}.")

        # bottleneck: a robot type that is almost always busy
        for role, samples in self.busy.items():
            if len(samples) >= 60 * 9 and 100 * sum(samples) / len(samples) >= BUSY_PCT:
                add(WARNING, f"{role.capitalize()} robots {100 * sum(samples) // len(samples)}% busy "
                             f"over the last 10 minutes: add more {role} robots.")

        # congestion: 3x3 areas where robots waited a lot recently
        area = {}
        for _, (r, c) in self.recent_waits:
            key = (r // 3, c // 3)
            area[key] = area.get(key, 0) + 1
        for (ar, ac), n in sorted(area.items(), key=lambda kv: -kv[1])[:3]:
            if n >= CONGESTION_S:
                add(WARNING, f"Congestion near row {ar * 3 + 1}, col {ac * 3 + 1}: "
                             f"robots waited {n}s there in the last 5 minutes.", (ar * 3 + 1, ac * 3 + 1))

        rank = {CRITICAL: 0, WARNING: 1, INFO: 2}
        return sorted(out, key=lambda a: rank[a["level"]])
