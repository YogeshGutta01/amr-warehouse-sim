"""Step 4: a real warehouse flow with three kinds of robot.

    INBOUND DOCK (I) --putaway robot--> STORAGE (rack faces)
                     \--storage full--> BUFFER (B) --when a location frees up--> STORAGE
    STORAGE --picker robot, many stops--> PRE-WRAP STP (W)
    PRE-WRAP STP --wrap robot--> WRAPPER INFEED (X) ==wrapper== OUTFEED (Y)
    OUTFEED --wrap robot--> POST-WRAP STP (Z) --> shipped on a truck

Each robot has a ROLE and only takes jobs for that role:
  putaway  (parks on 'u')  moves whole pallets from an inbound dock to an empty storage location
  picker   (parks on 'k')  gets a pick task holding several customer orders, drives to every
                           storage location on it, then drops the finished pallet on a pre-wrap STP
  wrap     (parks on 'r')  pre-wrap STP -> wrapper infeed, and wrapper outfeed -> post-wrap STP

A job is just a list of stops. At each stop the robot drives there, works
for a few seconds (load, pick, drop), and then something happens in the
warehouse (a pallet moves, stock goes down). See `Stop` and `update_task`.

All the numbers you might want to change are in the layout file's
"operations" section (layouts/three-roles.json), with defaults in OPS_DEFAULTS.
"""
import math
from collections import deque
from dataclasses import dataclass, field

from robot import BATTERY_PER_CELL, Robot
from orders import OrderBook
from sim import LOW_BATTERY, RESERVE, TRAFFIC_MARGIN, Simulation

OPS_DEFAULTS = {
    "inbound_pallet_every_s": 90,  # a single pallet arrives at a dock this often (0 = off)
    "truck_every_s": 0,  # or: a whole truck arrives this often (0 = off) ...
    "pallets_per_truck": 10,  # ... carrying this many pallets
    "pick_task_every_s": 30,  # a new pick task appears this often
    "orders_per_task": [2, 4],  # each pick task holds this many customer orders (min, max)
    "stops_per_task": [3, 6],  # storage locations a picker visits per task (min, max)
    "pick_seconds": 3,  # time to pick at one location
    "handle_seconds": 2,  # time to lift or set down a pallet
    "wrap_seconds": 20,  # time the wrapper needs per pallet
    "ship_after_s": 60,  # a wrapped pallet leaves on a truck this long after reaching post-wrap
    "initial_fill": 0.6,  # share of storage locations that start with stock
    "cases_per_pallet": 40,
    "opportunity_charge_below": 50,  # an idle robot with nothing to do tops up below this %
}

ROLES = {  # role: (parking character, name prefix, colours)
    "putaway": ("u", "PUT", [(52, 120, 246), (96, 158, 255), (30, 86, 190)]),
    "picker": ("k", "PICK", [(0, 168, 136), (70, 205, 180), (0, 125, 100), (120, 225, 200)]),  # aqua
    "wrap": ("r", "WRAP", [(240, 140, 40), (255, 185, 90), (200, 100, 20)]),
}


@dataclass
class Pallet:
    id: int
    kind: str  # "inbound" (full pallet of one product) or "order" (built by a picker)
    cases: int
    task: int = None  # pick task that built it
    created: float = 0.0
    wrapped: bool = False
    post_at: float = None  # when it reached a post-wrap STP


@dataclass
class Stop:
    cell: tuple
    going: str  # label while driving, e.g. "to storage"
    working: str  # label while working there, e.g. "storing pallet"
    seconds: float
    done: object = None  # function(robot) run when the work is finished
    choose: object = None  # if cell is None: function() that picks the cell when we get there
    waiting: str = "waiting for a free spot"  # label while choose() has nothing free yet
    ready: object = None  # function() -> bool: the work can't start until this is true


@dataclass
class Job:
    kind: str
    stops: list
    index: int = 0

    @property
    def stop(self):
        return self.stops[self.index]


@dataclass
class PickTask:
    id: int
    orders: list  # customer order numbers
    lines: list  # [(location, cases)]
    created: float
    requested: str = None  # picker chosen by the manager (None = auto)
    urgent: bool = False
    robot: str = None
    stp: tuple = None
    started: float = None
    picked: int = 0
    done: float = None

    @property
    def status(self):
        if self.done is not None:
            return "done"
        if self.robot is None:
            return "waiting"
        if self.picked < len(self.lines):
            return "picking"
        return "delivering"


class OpsSimulation(Simulation):
    def __init__(self, warehouse, seed=1, planner="cooperative", **overrides):
        self.cfg = {**OPS_DEFAULTS, **warehouse.operations, **overrides}
        super().__init__(warehouse, order_interval=None, seed=seed, planner=planner)
        for robot in self.robots:  # big warehouses need robots with bigger batteries
            robot.battery_per_cell = self.cfg.get("battery_per_cell", robot.battery_per_cell)
        cfg, rng = self.cfg, self.rng
        # the warehouse's "things": where pallets and stock are right now
        self.stock = {loc: 0 for loc in warehouse.rack_faces}  # cases at each storage location
        self.reserved = {loc: 0 for loc in self.stock}  # cases promised to pick tasks
        for loc in self.stock:
            if rng.random() < cfg["initial_fill"]:
                self.stock[loc] = cfg["cases_per_pallet"]
        self.docks = {c: None for c in warehouse.cells_of.get("I", [])}
        self.buffer = {c: None for c in warehouse.cells_of.get("B", [])}  # overflow for putaway
        self.prewrap = {c: None for c in warehouse.cells_of.get("W", [])}
        self.postwrap = {c: None for c in warehouse.cells_of.get("Z", [])}
        self.infeed_cell = warehouse.cells_of["X"][0]
        self.outfeed_cell = warehouse.cells_of["Y"][0]
        self.infeed = self.outfeed = None
        self.wrapping = None  # [pallet, seconds left]
        self.claimed = set()  # cells a robot is already on its way to use
        self.tasks = deque()  # pick tasks waiting for a picker
        self.active_tasks = []
        self.done_tasks = []
        self.next_pallet = 1
        self.next_task = 1
        self.next_order = 1
        self.next_inbound_at = 0.0
        self.next_truck_at = 20.0  # first truck shortly after the start
        self.next_task_at = 0.0
        self.inbound_waiting = 0  # pallets on trucks with no free dock yet
        self.count = {"received": 0, "stored": 0, "buffered": 0, "trucks": 0, "orders_picked": 0, "wrapped": 0, "shipped": 0}
        # Step 6: customer orders. "orders" mode works from an order book; "tasks" mode
        # (the default for older layouts) makes up pick tasks directly, as before.
        self.book = OrderBook(self)
        self.task_by_id = {}
        self.next_order_at = 0.0

    def make_robots(self, warehouse, n_robots=None):
        robots = []
        for role, (char, prefix, colors) in ROLES.items():
            for i, cell in enumerate(warehouse.cells_of.get(char, [])):
                robot = Robot(f"{prefix}-{i + 1}", cell, colors[i % len(colors)])
                robot.role = role
                robot.job = None
                robot.carrying = None
                robot.label = "idle"
                robots.append(robot)
        return robots

    # ---- things arriving -----------------------------------------------------
    def new_pallet(self, kind, cases, task=None):
        p = Pallet(self.next_pallet, kind, cases, task, self.time)
        self.next_pallet += 1
        return p

    def generate(self):
        cfg, rng = self.cfg, self.rng
        if cfg["inbound_pallet_every_s"] and self.time >= self.next_inbound_at:
            self.inbound_waiting += 1
            self.next_inbound_at += cfg["inbound_pallet_every_s"]
        if cfg.get("truck_every_s") and self.time >= self.next_truck_at:
            self.truck_arrives()
            self.next_truck_at += cfg["truck_every_s"]
        while self.inbound_waiting:  # unload the truck onto any free dock
            free = [d for d, p in self.docks.items() if p is None and d not in self.claimed]
            if not free:
                break
            self.docks[rng.choice(free)] = self.new_pallet("inbound", cfg["cases_per_pallet"])
            self.inbound_waiting -= 1
            self.count["received"] += 1
        if cfg.get("order_mode") == "orders":
            if cfg.get("order_every_s") and self.time >= self.next_order_at:
                self.book.add_random()
                self.next_order_at += cfg["order_every_s"]
        elif cfg["pick_task_every_s"] and self.time >= self.next_task_at:
            self.add_pick_task()
            self.next_task_at += cfg["pick_task_every_s"]
        self.book.release()  # imported or typed-in orders work on every layout

    def truck_arrives(self, pallets=None):
        """A truck backs up to the docks: its pallets are unloaded onto the docks
        as fast as putaway robots clear them."""
        n = pallets or self.cfg.get("pallets_per_truck", 10)
        self.inbound_waiting += n
        self.count["trucks"] += 1
        return n

    def add_pick_task(self, n_orders=None, robot=None, urgent=False):
        """A pick task = several customer orders picked onto one pallet.
        Stock is promised (reserved) now, so two tasks never count on the same cases."""
        rng = self.rng
        lo, hi = self.cfg["stops_per_task"]
        have = [loc for loc in self.stock if self.stock[loc] - self.reserved[loc] > 0]
        if not have:
            return None
        n_orders = n_orders or rng.randint(*self.cfg["orders_per_task"])
        locs = rng.sample(have, min(len(have), rng.randint(max(lo, n_orders), max(hi, n_orders))))
        lines = []
        for loc in locs:
            cases = min(rng.randint(1, 4), self.stock[loc] - self.reserved[loc])
            self.reserved[loc] += cases
            lines.append((loc, cases))
        orders = list(range(self.next_order, self.next_order + n_orders))
        self.next_order += n_orders
        task = PickTask(self.next_task, orders, lines, self.time, robot, urgent)
        self.task_by_id[task.id] = task
        self.next_task += 1
        if urgent:
            self.tasks.appendleft(task)
        else:
            self.tasks.append(task)
        return task

    def add_task_for_orders(self, orders):
        """One pick task (one pallet) for a batch of customer orders from the order book."""
        need = {}
        for order in orders:
            for sku, qty in order.lines:
                loc = self.book.loc_of[sku]
                need[loc] = need.get(loc, 0) + qty
        for loc, qty in need.items():
            self.reserved[loc] += qty
        urgent = any(o.priority == "urgent" for o in orders)
        task = PickTask(self.next_task, [o.id for o in orders], list(need.items()), self.time, None, urgent)
        self.task_by_id[task.id] = task
        self.next_task += 1
        for o in orders:
            o.task = task.id
        self.book.event(task.orders, "queued")
        (self.tasks.appendleft if urgent else self.tasks.append)(task)
        return task

    def orders_of(self, pallet):
        task = self.task_by_id.get(pallet.task) if pallet else None
        return task.orders if task else []

    @property
    def outbound_guess(self):
        """A pre-wrap STP, used only to estimate trip length for the battery check."""
        return next(iter(self.prewrap))

    def cancel_task(self, task_id):
        for task in self.tasks:
            if task.id == task_id:
                for loc, cases in task.lines:
                    self.reserved[loc] -= cases
                self.tasks.remove(task)
                self.book.event(task.orders, "waiting")  # its orders go back in the queue
                for oid in task.orders:
                    if oid in self.book.orders:
                        self.book.orders[oid].task = None
                return True
        return False

    # ---- the wrapper machine and the trucks -------------------------------
    def run_wrapper(self, dt):
        if self.wrapping is None and self.infeed and self.outfeed is None:
            self.wrapping = [self.infeed, self.cfg["wrap_seconds"]]
            self.book.event(self.orders_of(self.infeed), "wrapping")
            self.infeed = None
        if self.wrapping:
            self.wrapping[1] -= dt
            if self.wrapping[1] <= 0 and self.outfeed is None:
                self.outfeed = self.wrapping[0]
                self.outfeed.wrapped = True
                self.wrapping = None
                self.count["wrapped"] += 1

    def ship(self):
        for cell, pallet in self.postwrap.items():
            if pallet and self.time - pallet.post_at >= self.cfg["ship_after_s"]:
                self.book.event(self.orders_of(pallet), "shipped")
                self.postwrap[cell] = None
                self.count["shipped"] += 1

    # ---- choosing robots for jobs ------------------------------------------
    def free_robots(self, role, name=None):
        return [r for r in self.robots if r.role == role and self.available(r)
                and (name is None or r.name == name)]

    def nearest(self, cells, target):
        return min(cells, key=lambda c: abs(c[0] - target[0]) + abs(c[1] - target[1]), default=None)

    def battery_ok(self, robot, cells):
        """Enough battery to drive to every cell in turn and then to a charger?"""
        here, total = robot.next or robot.at, 0
        for cell in cells:
            total += abs(cell[0] - here[0]) + abs(cell[1] - here[1])
            here = cell
        total += min(abs(c[0] - here[0]) + abs(c[1] - here[1]) for c in self.chargers)
        return robot.battery >= total * robot.battery_per_cell * TRAFFIC_MARGIN + RESERVE

    def pick_robot(self, candidates, first_cell, all_cells):
        ok = [r for r in candidates if self.battery_ok(r, all_cells)]
        return self.nearest_robot(ok, first_cell)

    def nearest_robot(self, robots, cell):
        if not robots:
            return None
        return min(robots, key=lambda r: abs(r.at[0] - cell[0]) + abs(r.at[1] - cell[1]))

    def assign_orders(self):  # called every step by Simulation; here it hands out jobs
        self.assign_putaway()
        self.assign_picking()
        self.assign_wrapping()

    def empty_locations(self):
        return [loc for loc, n in self.stock.items()
                if n == 0 and self.reserved[loc] == 0 and loc not in self.claimed]

    def assign_putaway(self):
        """Putaway robots have three kinds of job:
          1. buffer -> storage: a pallet waiting in the buffer gets the next free location (oldest first)
          2. dock -> storage:   the normal case
          3. dock -> buffer:    storage is full, so park the pallet in the buffer for now,
                                which frees the dock for the next truck
        """
        hs = self.cfg["handle_seconds"]

        def take_from(places, cell):
            def take(r):
                r.carrying, places[cell] = places[cell], None
                self.claimed.discard(cell)
            return take

        def store(r, loc):
            self.stock[loc] = r.carrying.cases
            r.carrying = None
            self.claimed.discard(loc)
            self.count["stored"] += 1

        def park(r, b):
            self.buffer[b], r.carrying = r.carrying, None
            self.claimed.discard(b)
            self.count["buffered"] += 1

        # 1. empty the buffer first: those pallets have waited longest
        waiting = sorted((c for c, p in self.buffer.items() if p and c not in self.claimed),
                         key=lambda c: self.buffer[c].created)
        for b in waiting:
            loc = self.nearest(self.empty_locations(), b)
            if loc is None:
                break  # still no room in storage
            robot = self.pick_robot(self.free_robots("putaway"), b, [b, loc])
            if robot is None:
                return
            self.claimed |= {b, loc}
            self.start_job(robot, Job("putaway", [
                Stop(b, "to buffer", "lifting pallet from buffer", hs, take_from(self.buffer, b)),
                Stop(loc, "to storage", "storing pallet", hs, lambda r, loc=loc: store(r, loc))]))

        # 2 and 3. pallets at the inbound docks
        for dock, pallet in self.docks.items():
            if pallet is None or dock in self.claimed:
                continue
            # an empty location that waiting orders need is refilled first (a "backorder")
            wanted = self.book.backordered() & set(self.empty_locations())
            loc = self.nearest(wanted, dock) or self.nearest(self.empty_locations(), dock)
            if loc is not None:
                last = Stop(loc, "to storage", "storing pallet", hs, lambda r, loc=loc: store(r, loc))
            else:
                free = [c for c, p in self.buffer.items() if p is None and c not in self.claimed]
                loc = self.nearest(free, dock)
                if loc is None:
                    return  # storage AND buffer are full: pallets stay on the docks
                last = Stop(loc, "to buffer (storage full)", "parking pallet in buffer", hs,
                            lambda r, b=loc: park(r, b))
            robot = self.pick_robot(self.free_robots("putaway"), dock, [dock, loc])
            if robot is None:
                return
            self.claimed |= {dock, loc}
            self.start_job(robot, Job("putaway", [
                Stop(dock, "to inbound dock", "lifting pallet", hs, take_from(self.docks, dock)),
                last]))

    def assign_picking(self):
        free_stps = sum(1 for c, p in self.prewrap.items() if p is None and c not in self.claimed)
        for task in list(self.tasks):
            # Back-pressure: only start a task if its pallet will have a free STP to go to.
            # (The exact STP is chosen when picking is finished: the nearest free one.)
            on_the_way = sum(1 for t in self.active_tasks if t.stp is None)
            if on_the_way >= free_stps:
                return  # the outbound is backed up: pickers wait instead of crowding it
            pickers = self.free_robots("picker", task.requested)
            if not pickers:
                continue
            # visit the locations in a sensible order: always the nearest one next
            start = self.nearest_robot(pickers, task.lines[0][0]).at
            todo, tour, here = list(task.lines), [], start
            stp = None
            while todo:
                line = min(todo, key=lambda ln: abs(ln[0][0] - here[0]) + abs(ln[0][1] - here[1]))
                todo.remove(line)
                tour.append(line)
                here = line[0]
            robot = self.pick_robot(pickers, tour[0][0], [loc for loc, _ in tour] + [self.outbound_guess])
            if robot is None:
                continue
            self.tasks.remove(task)
            self.active_tasks.append(task)
            task.robot, task.stp, task.started, task.lines = robot.name, stp, self.time, tour
            self.book.event(task.orders, "picking")
            robot.carrying = self.new_pallet("order", 0, task.id)
            n = len(tour)
            stops = []
            for i, (loc, cases) in enumerate(tour, 1):
                def pick(r, loc=loc, cases=cases, task=task):
                    self.stock[loc] -= cases
                    self.reserved[loc] -= cases
                    r.carrying.cases += cases
                    task.picked += 1
                stops.append(Stop(loc, f"to pick {i}/{n}", f"waiting for operator ({i}/{n})",
                                  self.cfg["pick_seconds"], pick))

            def choose_stp(task=task, robot=robot):
                free = [c for c, p in self.prewrap.items() if p is None and c not in self.claimed]
                stp = self.nearest(free, robot.at)
                if stp is not None:
                    self.claimed.add(stp)
                    task.stp = stp
                return stp

            def drop(r, task=task):
                self.prewrap[task.stp] = r.carrying
                r.carrying = None
                self.claimed.discard(task.stp)
                task.done = self.time
                self.book.event(task.orders, "on pre-wrap STP")
                self.active_tasks.remove(task)
                self.done_tasks.append(task)
                self.count["orders_picked"] += len(task.orders)

            stops.append(Stop(None, "to pre-wrap STP", "dropping pallet", self.cfg["handle_seconds"],
                              drop, choose_stp, "waiting for a free pre-wrap STP"))
            self.start_job(robot, Job("pick", stops))

    def assign_wrapping(self):
        hs = self.cfg["handle_seconds"]
        # 1st priority: clear the wrapper outfeed so the wrapper never stops
        # The robot is sent while the wrapper is still wrapping, so it is already
        # waiting at the outfeed when the pallet comes out.
        z = next((c for c, p in self.postwrap.items() if p is None and c not in self.claimed), None)
        if (self.outfeed or self.wrapping) and self.outfeed_cell not in self.claimed and z:
            robot = self.pick_robot(self.free_robots("wrap"), self.outfeed_cell, [self.outfeed_cell, z])
            if robot:
                self.claimed |= {self.outfeed_cell, z}

                def take(r):
                    r.carrying, self.outfeed = self.outfeed, None
                    self.claimed.discard(self.outfeed_cell)

                def drop(r, z=z):
                    r.carrying.post_at = self.time
                    self.book.event(self.orders_of(r.carrying), "waiting for truck")
                    self.postwrap[z], r.carrying = r.carrying, None
                    self.claimed.discard(z)

                self.start_job(robot, Job("unwrap", [
                    Stop(self.outfeed_cell, "to wrapper outfeed", "lifting wrapped pallet", hs, take,
                         ready=lambda: self.outfeed is not None),
                    Stop(z, "to post-wrap STP", "dropping pallet", hs, drop)]))
        # 2nd: feed the wrapper from a pre-wrap STP. Up to two feeders at once: the
        # second lifts its pallet and waits at the STP until the infeed is free, so the
        # wrapper doesn't stand idle while a robot drives over.
        # Always leave one wrap robot free to clear the outfeed, or the wrapper could
        # end up waiting on robots that are waiting on the wrapper (a deadlock).
        feeders = sum(1 for r in self.robots if r.job and r.job.kind == "wrap")
        n_wrap = sum(1 for r in self.robots if r.role == "wrap")
        if feeders < min(2, max(1, n_wrap - 1)):
            full = [c for c, p in self.prewrap.items() if p and c not in self.claimed]
            if full:
                # most urgent orders first (priority, then due time), then the oldest pallet
                w = min(full, key=lambda c: (self.book.urgency(self.orders_of(self.prewrap[c])),
                                             self.prewrap[c].created))
                robot = self.pick_robot(self.free_robots("wrap"), w, [w, self.infeed_cell])
                if robot:
                    self.claimed.add(w)

                    def take(r, w=w):
                        r.carrying, self.prewrap[w] = self.prewrap[w], None
                        self.claimed.discard(w)

                    def load(r):
                        self.infeed, r.carrying = r.carrying, None
                        self.claimed.discard(self.infeed_cell)

                    self.start_job(robot, Job("wrap", [
                        Stop(w, "to pre-wrap STP", "lifting pallet", hs, take),
                        Stop(None, "to wrapper infeed", "loading wrapper", hs, load, self.free_infeed,
                             "holding pallet until the wrapper infeed is free")]))

    def free_infeed(self):
        if self.infeed is None and self.infeed_cell not in self.claimed:
            self.claimed.add(self.infeed_cell)
            return self.infeed_cell
        return None

    # ---- doing jobs ---------------------------------------------------------
    def start_job(self, robot, job):
        robot.job = job
        self.go_to_stop(robot)

    def go_to_stop(self, robot):
        stop = robot.job.stop
        if stop.cell is None:  # the cell is picked at the last moment (e.g. a free pre-wrap STP)
            stop.cell = stop.choose()
            if stop.cell is None:
                robot.state, robot.label = "job_wait", stop.waiting
                return
        robot.state, robot.label = "job_go", stop.going
        # book the stop cell for the whole time we'll be working there
        self.send(robot, stop.cell, hold=int(stop.seconds * robot.speed) + 2)

    def update_task(self, robot, dt):
        if robot.job is None:  # idle, going to charge, charging: same as Step 2
            # "opportunity charging": no work right now and battery not full? top up.
            if (robot.state == "idle" and robot.arrived
                    and robot.battery < self.cfg["opportunity_charge_below"]):
                self.send_to_charger(robot)
            super().update_task(robot, dt)
            robot.label = {"idle": "idle", "to_charger": "to charger",
                           "charging": "charging"}.get(robot.state, robot.state)
            if robot.state == "idle" and robot.at != robot.home and not robot.arrived:
                robot.label = "returning to park"
            return
        stop = robot.job.stop
        if robot.state == "job_wait":
            self.go_to_stop(robot)  # try again
        elif robot.state == "job_go" and robot.arrived:
            if robot.at == stop.cell and stop.ready and not stop.ready():
                robot.label = "waiting for the wrapper to finish"  # arrived early: wait here
            elif robot.at == stop.cell:
                robot.state, robot.label, robot.timer = "job_work", stop.working, stop.seconds
            else:
                self.send(robot, stop.cell)  # route was lost (blocked): plan again
        elif robot.state == "job_work":
            robot.timer -= dt
            if robot.timer <= 0:
                if stop.done:
                    stop.done(robot)
                robot.job.index += 1
                if robot.job.index < len(robot.job.stops):
                    self.go_to_stop(robot)
                else:
                    robot.job, robot.state, robot.label = None, "idle", "idle"

    def command(self, robot, action):
        if action in ("charge", "home") and robot.job:
            return f"{robot.name} is busy ({robot.label}); try again when it is idle"
        return super().command(robot, action)

    def step(self, dt):
        self.time += dt
        self.generate()
        self.run_wrapper(dt)
        self.ship()
        self.assign_orders()
        if self.tick % 20 == 0:
            self.table.forget_before(self.tick - 1)
        for robot in self.robots:
            if robot.paused:
                continue
            self.update_task(robot, dt)
            robot.update(dt, self.traffic)
            self.unblock(robot)

    # ---- numbers for the dashboard -----------------------------------------
    def stats(self):
        minutes = max(self.time / 60, 1e-9)
        times = [t.done - t.created for t in self.done_tasks]
        full = sum(1 for n in self.stock.values() if n > 0)
        return {
            "time": self.time,
            "received": self.count["received"],
            "stored": self.count["stored"],
            "tasks_done": len(self.done_tasks),
            "tasks_waiting": len(self.tasks),
            "orders_picked": self.count["orders_picked"],
            "orders_per_hour": self.count["orders_picked"] / minutes * 60,
            "wrapped": self.count["wrapped"],
            "shipped": self.count["shipped"],
            "avg_task_s": sum(times) / len(times) if times else 0.0,
            "storage_used": full / max(1, len(self.stock)),
            "in_buffer": sum(1 for p in self.buffer.values() if p),
            "buffered": self.count["buffered"],
            "inbound_waiting": self.inbound_waiting,
            "wait_s": sum(r.total_wait for r in self.robots),
            "charges": self.charges,
        }
