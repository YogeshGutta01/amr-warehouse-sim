"""Step 4: a real warehouse flow with three kinds of robot.

    INBOUND DOCK (I) --AP bot--> STORAGE (rack faces)
                     \--storage full--> BUFFER (B) --when a location frees up--> STORAGE
    STORAGE --L bot, many stops--> PRE-WRAP STP (W)
    PRE-WRAP STP --H bot--> WRAPPER INFEED (X) ==wrapper== OUTFEED (Y)
    OUTFEED --H bot--> POST-WRAP STP (Z) --> shipped on a truck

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
from assign import ManualQueue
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
    "initial_buffer_fill": 0,  # share of buffer spots that start with a pallet on them
    # the palomat (Step 8), used only if the layout has one (M) and empty-pallet drops (E)
    "palomat_capacity": 30,  # empty pallets the palomat can hold
    "palomat_start": 20,  # empty pallets in it at the start
    "empty_stack": 15,  # empty pallets per drop location
    "palomat_load_s": 20,  # time to load one stack from a drop location into the palomat
    "max_empty_jobs": 3,  # AP bots fetching empty pallets at the same time, at most
    "empties_per_truck": 5,  # new empty pallets each inbound truck also brings, stacked on the drops
    "cases_per_pallet": 40,
    "charge_below": 20,
    "fault_rate_per_robot_h": 0,  # random E-stops, Wi-Fi drops and blocked sensors per robot per hour (Step 11b)
    "break_charge_to": 90,  # during a shift break, idle robots charge if below this %  # yogi's rule: below this %, a robot finishes its task, then goes to charge
    "opportunity_charge_below": 50,  # an idle robot with nothing to do tops up below this %
}

ROLES = {  # role: (parking character, name prefix, colours)
    "putaway": ("u", "AP", [(52, 120, 246), (96, 158, 255), (30, 86, 190)]),
    "picker": ("k", "L", [(0, 168, 136), (70, 205, 180), (0, 125, 100), (120, 225, 200)]),  # aqua
    "wrap": ("r", "H", [(240, 140, 40), (255, 185, 90), (200, 100, 20)]),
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
    ready_label: str = "waiting for the wrapper to finish"
    pallet: object = None  # function() -> bool: is the pallet the robot comes for still here? (Step 10)


@dataclass
class Job:
    kind: str
    stops: list
    index: int = 0
    wrapper: object = None  # for wrap jobs: which wrapper the pallet goes to
    manual: object = None  # the hand-assigned task this job carries out, if any

    @property
    def stop(self):
        return self.stops[self.index]


@dataclass
class Wrapper:
    """One stretch-wrapper machine (Step 9: a warehouse can have several).
    A H bot puts a pallet on its infeed (X); it is wrapped, then waits on the
    outfeed (Y) until a H bot takes it to a post-wrap STP."""
    name: str
    infeed_cell: tuple
    outfeed_cell: tuple
    infeed: object = None
    outfeed: object = None
    wrapping: list = None  # [pallet, seconds left]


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
    has_pallet: bool = False  # Step 8: collected its empty pallet from the palomat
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
        # wrappers: each infeed X is paired with the nearest outfeed Y on its right
        outs = list(warehouse.cells_of["Y"])
        self.wrappers = []
        for i, x in enumerate(sorted(warehouse.cells_of["X"]), 1):
            if not outs:
                break
            y = min(outs, key=lambda c: (c[0] != x[0], c[1] < x[1], abs(c[0] - x[0]) + abs(c[1] - x[1])))
            outs.remove(y)
            self.wrappers.append(Wrapper(f"WRAPPER{i}" if i > 1 or len(warehouse.cells_of["X"]) > 1 else "WRAPPER", x, y))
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
        self.count = {"received": 0, "stored": 0, "buffered": 0, "trucks": 0, "orders_picked": 0, "wrapped": 0, "shipped": 0,
                      "empties": 0}
        # Step 6: customer orders. "orders" mode works from an order book; "tasks" mode
        # (the default for older layouts) makes up pick tasks directly, as before.
        self.book = OrderBook(self)
        # Step 7: tasks a person assigns by hand, and short names for places
        self.manual = ManualQueue(self)
        self.names = {}
        for w in self.wrappers:
            self.names[w.infeed_cell] = f"{w.name} infeed"
            self.names[w.outfeed_cell] = f"{w.name} outfeed"
        for places, prefix in ((self.docks, "IN"), (self.buffer, "BUF"), (self.prewrap, "PRE"), (self.postwrap, "POST")):
            for i, c in enumerate(sorted(places), 1):
                self.names[c] = f"{prefix}{i}"
        for loc, sku in self.book.sku_of.items():
            self.names[loc] = "S" + sku[4:]  # storage location that holds SKU-0042 is S0042
        # Step 8: the palomat hands each picker an empty pallet; emptied storage
        # pallets are taken back to the empty-pallet drops, which refill the palomat
        self.palomat = (warehouse.cells_of.get("M") or [None])[0]
        self.palomat_stock = cfg["palomat_start"] if self.palomat else 0
        self.palomat_timer = 0.0
        self.drops = {c: cfg["empty_stack"] // 2 for c in warehouse.cells_of.get("E", [])}  # empty pallets stacked on each
        if self.palomat:  # a real warehouse is mid-week: many locations are part-picked already
            for loc, n in self.stock.items():
                if n:
                    self.stock[loc] = rng.randint(1, n)
        self.empties = set()  # storage locations holding an empty pallet that must be taken away
        self.empty_since = {}  # when each one was emptied
        self.extractions = {}  # location -> extraction task in progress
        self.extracted = deque(maxlen=20)  # the last finished extractions
        self.pending_drop = {}  # empty pallets on their way to each drop
        for i, c in enumerate(sorted(self.drops), 1):
            self.names[c] = f"EMPTY{i}"
        if self.palomat:
            self.names[self.palomat] = "PALOMAT"
        # Step 10: a robot that finds no pallet where it was sent ends the task and flags the place
        self.flagged = {}  # cell -> the exception: a pallet was expected there but wasn't
        self.exceptions = deque(maxlen=30)
        if cfg.get("initial_buffer_fill"):
            self.fill_buffer(cfg["initial_buffer_fill"])
        self.task_by_id = {}
        # Step 11: shifts and breaks (every robot works every shift)
        from shifts import ShiftManager
        self.shifts = ShiftManager(self)
        # Step 11b: live issues (robot faults, owners, hotspots, replay)
        from issues import Issues
        self.issues = Issues(self)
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

    def fill_buffer(self, share=1.0):
        """Put inbound pallets on free buffer spots (as if storage was full when they came in).
        Returns how many pallets were added. AP bots (Any Pallet) move them on to storage
        as soon as storage locations are empty, oldest pallet first."""
        free = [c for c, p in self.buffer.items() if p is None and c not in self.claimed]
        n = round(len(self.buffer) * share) - (len(self.buffer) - len(free))
        for c in self.rng.sample(free, max(0, min(n, len(free)))):
            self.buffer[c] = self.new_pallet("inbound", self.cfg["cases_per_pallet"])
        return max(0, min(n, len(free)))

    def truck_arrives(self, pallets=None):
        """A truck backs up to the docks: its pallets are unloaded onto the docks
        as fast as AP bots clear them."""
        n = pallets or self.cfg.get("pallets_per_truck", 10)
        self.inbound_waiting += n
        # Step 8: the truck also brings some new empty pallets for the palomat
        for _ in range(self.cfg["empties_per_truck"] if self.drops else 0):
            drop = min(self.drops, key=self.drops.get)
            if self.drops[drop] + self.pending_drop.get(drop, 0) < self.cfg["empty_stack"]:
                self.drops[drop] += 1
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

    def assign_pick_task(self, task_id, robot):
        """Give a waiting pick task to a chosen picker (None = any picker)."""
        task = next((t for t in self.tasks if t.id == task_id), None)
        if task is None:
            raise ValueError("only a waiting pick task can be (re)assigned")
        task.requested = robot
        return task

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
        for w in self.wrappers:
            if w.wrapping is None and w.infeed and w.outfeed is None:
                w.wrapping = [w.infeed, self.cfg["wrap_seconds"]]
                self.book.event(self.orders_of(w.infeed), "wrapping")
                w.infeed = None
            if w.wrapping:
                w.wrapping[1] -= dt
                if w.wrapping[1] <= 0 and w.outfeed is None:
                    w.outfeed = w.wrapping[0]
                    w.outfeed.wrapped = True
                    w.wrapping = None
                    self.count["wrapped"] += 1

    def ship(self):
        for cell, pallet in self.postwrap.items():
            if pallet and self.time - pallet.post_at >= self.cfg["ship_after_s"]:
                self.book.event(self.orders_of(pallet), "shipped")
                self.postwrap[cell] = None
                self.count["shipped"] += 1

    # ---- choosing robots for jobs ------------------------------------------
    def free_robots(self, role, name=None):
        if self.shifts.on_break():
            return []  # break: no new work starts; robots finish their task and charge
        held = self.manual.reserved_robots()  # robots waiting to do a hand-assigned task
        return [r for r in self.robots if r.role == role and self.available(r)
                and (name is None or r.name == name) and r.name not in held]

    def low_battery(self):
        return self.cfg["charge_below"]

    def place_name(self, cell):
        return self.names.get(tuple(cell), f"({cell[0]}, {cell[1]})") if cell else "–"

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
        self.manual.run()  # hand-assigned tasks go first
        self.assign_putaway()
        self.assign_picking()
        self.assign_wrapping()

    def empty_locations(self):
        return [loc for loc, n in self.stock.items()
                if n == 0 and self.reserved[loc] == 0 and loc not in self.claimed and loc not in self.empties]

    def assign_putaway(self):
        """AP bots (Any Pallet) have three kinds of job:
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

        # 0. take empty pallets out of storage to the empty-pallet drops (Step 8):
        #    that frees the location and refills the palomat
        self.assign_empties()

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
                Stop(b, "to buffer", "lifting pallet from buffer", hs, take_from(self.buffer, b),
                     pallet=lambda b=b: self.buffer[b] is not None),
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
                Stop(dock, "to inbound dock", "lifting pallet", hs, take_from(self.docks, dock),
                     pallet=lambda d=dock: self.docks[d] is not None),
                last]))

    def assign_empties(self):
        """Extraction tasks: a AP bot takes an empty pallet out of storage."""
        if not self.drops:
            return
        busy = sum(1 for r in self.robots if r.job and r.job.kind == "empty")
        for loc in sorted(self.empties - self.claimed):
            if busy >= self.cfg["max_empty_jobs"]:
                return
            drop = self.free_drop(loc)
            if drop is None:
                return  # every drop is full: the palomat must take some first
            robot = self.pick_robot(self.free_robots("putaway"), loc, [loc, drop])
            if robot is None:
                return
            busy += 1
            self.start_job(robot, Job("empty", self.extract_stops(robot, loc, drop)))

    def free_drop(self, loc):
        cap = self.cfg["empty_stack"]
        room = [d for d, n in self.drops.items() if cap - n - self.pending_drop.get(d, 0) > 0]
        return self.nearest(room, loc)

    def extract_stops(self, robot, loc, drop, done=None, note=""):
        """Storage location -> empty-pallet drop. Claims both and records the extraction."""
        hs = self.cfg["handle_seconds"]
        self.claimed.add(loc)
        self.pending_drop[drop] = self.pending_drop.get(drop, 0) + 1
        ex = {"loc": loc, "drop": drop, "robot": robot.name, "status": "on the way", "since": self.time,
              "found": self.empty_since.get(loc, self.time), "manual": bool(note)}
        self.extractions[loc] = ex

        def lift(r):
            r.carrying = self.new_pallet("empty", 0)
            self.empties.discard(loc)
            self.claimed.discard(loc)
            ex["status"] = "carrying to drop"

        def stack(r):
            r.carrying = None
            self.drops[drop] += 1
            self.pending_drop[drop] -= 1
            self.count["empties"] += 1
            ex["status"], ex["done"] = "done", self.time
            self.extractions.pop(loc, None)
            self.extracted.append(ex)
            if done:
                done(drop)

        return [Stop(loc, f"to {self.place_name(loc)} for an empty pallet{note}", "lifting empty pallet", hs, lift,
                     pallet=lambda: loc in self.empties),
                Stop(drop, f"to {self.place_name(drop)}{note}", "stacking empty pallet", hs, stack)]

    def run_palomat(self, dt):
        """An operator (or a conveyor) loads stacks from the drop locations into the palomat."""
        if not self.palomat:
            return
        cap = self.cfg["palomat_capacity"]
        full = max(self.drops, key=self.drops.get, default=None)
        if self.palomat_stock < cap and full and self.drops[full]:
            self.palomat_timer += dt
            if self.palomat_timer >= self.cfg["palomat_load_s"]:
                n = min(self.drops[full], cap - self.palomat_stock)
                self.drops[full] -= n
                self.palomat_stock += n
                self.palomat_timer = 0.0
        else:
            self.palomat_timer = 0.0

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
            if self.palomat:  # only start if the palomat has an empty pallet for this picker
                fetching = sum(1 for t in self.active_tasks if t.picked == 0 and not t.has_pallet)
                if self.palomat_stock <= fetching:
                    return
            first = [self.palomat] if self.palomat else []
            robot = self.pick_robot(pickers, tour[0][0], first + [loc for loc, _ in tour] + [self.outbound_guess])
            if robot is None:
                continue
            self.tasks.remove(task)
            self.active_tasks.append(task)
            task.robot, task.stp, task.started, task.lines = robot.name, stp, self.time, tour
            self.book.event(task.orders, "picking")
            n = len(tour)
            stops = []
            if self.palomat:  # Step 8: collect an empty pallet from the palomat first
                def get_palomat():
                    if self.palomat in self.claimed or self.palomat_stock <= 0:
                        return None
                    self.claimed.add(self.palomat)
                    return self.palomat

                def take_empty(r, task=task):
                    self.palomat_stock -= 1
                    task.has_pallet = True
                    r.carrying = self.new_pallet("order", 0, task.id)
                    self.claimed.discard(self.palomat)

                stops.append(Stop(None, "to palomat", "taking an empty pallet", self.cfg["handle_seconds"],
                                  take_empty, get_palomat, "waiting for the palomat"))
            else:
                robot.carrying = self.new_pallet("order", 0, task.id)
            for i, (loc, cases) in enumerate(tour, 1):
                def pick(r, loc=loc, cases=cases, task=task):
                    self.stock[loc] -= cases
                    self.reserved[loc] -= cases
                    r.carrying.cases += cases
                    if self.stock[loc] == 0 and self.drops:
                        self.empties.add(loc)  # the location's pallet is now empty
                        self.empty_since[loc] = self.time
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
        # 1st priority: clear each wrapper's outfeed so the wrapper never stops.
        # The robot is sent while the wrapper is still wrapping, so it is already
        # waiting at the outfeed when the pallet comes out.
        for wr in self.wrappers:
            z = next((c for c, p in self.postwrap.items() if p is None and c not in self.claimed), None)
            if not ((wr.outfeed or wr.wrapping) and wr.outfeed_cell not in self.claimed and z):
                continue
            robot = self.pick_robot(self.free_robots("wrap"), wr.outfeed_cell, [wr.outfeed_cell, z])
            if robot is None:
                break
            self.claimed |= {wr.outfeed_cell, z}
            self.start_job(robot, Job("unwrap", self.unwrap_stops(wr, z, hs)))
        # 2nd: feed the wrappers from the pre-wrap STPs. Up to two feeders per wrapper:
        # the second lifts its pallet and waits until the infeed is free, so the
        # wrapper doesn't stand idle while a robot drives over.
        # Always leave one H bot free to clear outfeeds, or a wrapper could
        # end up waiting on robots that are waiting on the wrapper (a deadlock).
        n_wrap = sum(1 for r in self.robots if r.role == "wrap")
        feeding = {id(w): 0 for w in self.wrappers}
        for r in self.robots:
            if r.job and r.job.kind == "wrap" and r.job.wrapper is not None:
                feeding[id(r.job.wrapper)] += 1
        while sum(feeding.values()) < max(1, n_wrap - 1):
            open_ = [w for w in self.wrappers if feeding[id(w)] < 2]
            full = [c for c, p in self.prewrap.items() if p and c not in self.claimed]
            if not open_ or not full:
                return
            # most urgent orders first (priority, then due time), then the oldest pallet
            stp = min(full, key=lambda c: (self.book.urgency(self.orders_of(self.prewrap[c])),
                                           self.prewrap[c].created))
            wr = min(open_, key=lambda w: (feeding[id(w)], abs(w.infeed_cell[0] - stp[0]) + abs(w.infeed_cell[1] - stp[1])))
            robot = self.pick_robot(self.free_robots("wrap"), stp, [stp, wr.infeed_cell])
            if robot is None:
                return
            self.claimed.add(stp)
            feeding[id(wr)] += 1
            self.start_job(robot, Job("wrap", self.wrap_stops(stp, wr, hs), wrapper=wr))

    def wrap_stops(self, stp, wr, hs, done=None, note=""):
        def take(r):
            r.carrying, self.prewrap[stp] = self.prewrap[stp], None
            self.claimed.discard(stp)

        def load(r):
            wr.infeed, r.carrying = r.carrying, None
            self.claimed.discard(wr.infeed_cell)
            if done:
                done()

        def free_infeed():
            if wr.infeed is None and wr.infeed_cell not in self.claimed:
                self.claimed.add(wr.infeed_cell)
                return wr.infeed_cell
            return None

        return [Stop(stp, f"to {self.place_name(stp)}{note}", "lifting pallet", hs, take),
                Stop(None, f"to {wr.name} infeed{note}", "loading wrapper", hs, load, free_infeed,
                     f"holding pallet until {wr.name} is free")]

    def unwrap_stops(self, wr, z, hs, done=None, note=""):
        """z: a post-wrap STP already claimed, or None to choose one after lifting."""
        target = {"z": z}

        def take(r):
            r.carrying, wr.outfeed = wr.outfeed, None
            self.claimed.discard(wr.outfeed_cell)

        def choose_post():
            if target["z"] is None:
                z2 = next((c for c, p in self.postwrap.items() if p is None and c not in self.claimed), None)
                if z2:
                    self.claimed.add(z2)
                    target["z"] = z2
            return target["z"]

        def drop(r):
            r.carrying.post_at = self.time
            self.book.event(self.orders_of(r.carrying), "waiting for truck")
            self.postwrap[target["z"]], r.carrying = r.carrying, None
            self.claimed.discard(target["z"])
            if done:
                done(target["z"])

        return [Stop(wr.outfeed_cell, f"to {wr.name} outfeed{note}", "lifting wrapped pallet", hs, take,
                     ready=lambda: wr.outfeed is not None),
                Stop(z, f"to post-wrap STP{note}", "dropping pallet", hs, drop, choose_post,
                     "waiting for a free post-wrap STP")]

    def start_manual(self, robot, task):
        """Build the job for a hand-assigned task (see assign.py)."""
        hs = self.cfg["handle_seconds"]
        q = self.manual
        if task.kind == "putaway":
            places = self.docks if task.source in self.docks else self.buffer

            def take(r, src=task.source):
                r.carrying, places[src] = places[src], None
                self.claimed.discard(src)

            def put(r, dst=task.dest):
                if dst in self.stock:
                    self.stock[dst] = r.carrying.cases
                    self.count["stored"] += 1
                else:
                    self.buffer[dst] = r.carrying
                    self.count["buffered"] += 1
                r.carrying = None
                self.claimed.discard(dst)
                q.finish(task)

            to = "to storage" if task.dest in self.stock else "to buffer"
            stops = [Stop(task.source, f"to {self.place_name(task.source)} (assigned)", "lifting pallet", hs, take,
                          pallet=lambda: places[task.source] is not None),
                     Stop(task.dest, f"{to} {self.place_name(task.dest)} (assigned)", "putting pallet down", hs, put)]
        elif task.kind == "extract":
            def done(drop):
                task.dest = drop
                q.finish(task)
            task.dest = task.dest or self.free_drop(task.source)
            return self.start_job(robot, Job("empty", self.extract_stops(robot, task.source, task.dest, done, " (assigned)")))
        elif task.kind == "wrap":
            wr = min(self.wrappers, key=lambda w: sum(1 for r in self.robots if r.job and r.job.wrapper is w))
            stops = self.wrap_stops(task.source, wr, hs, lambda: q.finish(task), " (assigned)")
            return self.start_job(robot, Job("wrap", stops, wrapper=wr))
        else:  # unwrap
            wr = next(w for w in self.wrappers if w.outfeed_cell == task.source)

            def done(z):
                task.dest = z
                q.finish(task)
            stops = self.unwrap_stops(wr, task.dest, hs, done, " (assigned)")
        self.start_job(robot, Job(task.kind, stops))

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
            if (robot.state == "idle" and self.shifts.on_break()
                    and robot.battery < self.cfg["break_charge_to"]):
                self.send_to_charger(robot)  # the break is the fleet's charging window
            low = robot.battery < self.cfg["charge_below"]
            super().update_task(robot, dt)  # below charge_below: straight to a charger
            brk = self.shifts.on_break() and robot.state in ("idle", "to_charger", "charging")
            robot.label = {"idle": "idle", "to_charger": f"battery below {self.cfg['charge_below']:g}%: to charger" if low
                           else "to charger", "charging": "charging"}.get(robot.state, robot.state)
            if robot.state == "idle" and robot.at != robot.home and not robot.arrived:
                robot.label = "returning to park"
            if brk:
                robot.label = "break: " + robot.label
            return
        stop = robot.job.stop
        if robot.state == "job_wait":
            self.go_to_stop(robot)  # try again
        elif robot.state == "job_go" and robot.arrived:
            if robot.at == stop.cell and stop.ready and not stop.ready():
                robot.label = stop.ready_label  # arrived early: wait here
            elif robot.at == stop.cell and stop.pallet and not stop.pallet():
                self.no_pallet(robot)  # Step 10: nothing to lift here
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

    # ---- Step 10: exceptions --------------------------------------------------
    def no_pallet(self, robot):
        """The robot's sensor finds no pallet where it was sent: flag the place, end the task, move on."""
        job, cell = robot.job, robot.job.stop.cell
        for s in job.stops[job.index:]:
            if s.cell:
                self.claimed.discard(s.cell)
        if job.kind == "empty":  # extraction: the drop no longer expects this pallet
            ex = self.extractions.pop(cell, None)
            if ex:
                self.pending_drop[ex["drop"]] -= 1
        if job.manual:
            job.manual.status, job.manual.finished = "failed", self.time
            job.manual.note = f"no pallet found at {self.place_name(cell)}"
        what = {"putaway": "put-away", "empty": "extraction"}.get(job.kind, job.kind)
        ex = {"cell": cell, "place": self.place_name(cell), "robot": robot.name, "task": what,
              "time": self.time, "reason": "no pallet found"}
        self.flagged[cell] = ex
        self.exceptions.append(ex)
        self.count["no_pallet"] = self.count.get("no_pallet", 0) + 1
        robot.job, robot.state = None, "idle"
        robot.label = f"no pallet at {self.place_name(cell)}: task ended"

    def remove_pallet(self, cell):
        """Someone takes a pallet away by hand (to test what robots do when it is missing)."""
        cell = tuple(cell)
        if any(r.job and r.state == "job_work" and r.job.stop.cell == cell for r in self.robots):
            return False  # a robot is lifting it right now
        for places in (self.docks, self.buffer):
            if cell in places and places[cell] is not None:
                places[cell] = None
                return True
        if cell in self.empties:
            self.empties.discard(cell)
            return True
        return False

    def clear_flag(self, cell):
        return self.flagged.pop(tuple(cell), None) is not None

    def robot_task(self, robot):
        """Where a robot's job takes its pallet from and to, by place name (Step 10)."""
        job = robot.job
        if job is None:
            return None
        names = [self.place_name(s.cell) if s.cell else "PALOMAT" if "palomat" in s.going
                 else "a free " + s.going.removeprefix("to ") for s in job.stops]
        cells = [list(s.cell) if s.cell else None for s in job.stops]
        start = 0
        if job.kind == "pick":  # it starts at the palomat, but the goods come from the first storage location
            start = next((i for i, s in enumerate(job.stops) if s.cell in self.stock), 0)
        return {"kind": job.kind, "from": names[start], "to": names[-1], "stops": names, "cells": cells,
                "index": job.index, "manual": job.manual.id if job.manual else None}

    def command(self, robot, action):
        if action == "resume" and getattr(robot, "fault", None):
            return f"{robot.name} has an open issue ({robot.fault}): release it in Live issues"
        if action in ("charge", "home") and robot.job:
            return f"{robot.name} is busy ({robot.label}); try again when it is idle"
        return super().command(robot, action)

    def step(self, dt):
        self.time += dt
        self.generate()
        self.run_wrapper(dt)
        self.run_palomat(dt)
        self.shifts.update(dt)
        self.issues.update(dt)
        if self.flagged and self.tick % 10 == 0:  # a pallet is back on a flagged place: clear the flag
            for c in [c for c in self.flagged if self.docks.get(c) or self.buffer.get(c) or c in self.empties]:
                del self.flagged[c]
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
            "palomat": self.palomat_stock if self.palomat else None,
            "empties_in_storage": len(self.empties),
            "empties_stacked": sum(self.drops.values()),
            "empties_returned": self.count["empties"],
            "buffered": self.count["buffered"],
            "inbound_waiting": self.inbound_waiting,
            "wait_s": sum(r.total_wait for r in self.robots),
            "charges": self.charges,
        }
