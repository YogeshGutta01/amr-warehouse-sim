"""Order management (Step 6, feature D).

Until now the simulator made up "pick tasks" directly. Real warehouses work from
customer ORDERS: each order has lines (an item and a quantity), a priority and a
time it must ship by. The fleet manager's job is to turn orders into pick tasks
in a sensible order, and then follow every order until it leaves on a truck:

    waiting -> queued (in a pick task) -> picking -> on pre-wrap STP -> wrapping -> waiting for truck -> shipped

Each storage location holds one item (SKU), so an order line such as
"SKU-0042 x 3" means "pick 3 cases at the location that holds SKU-0042".

Orders come from three places: random demand (like before), the manager's
"new order" form, and CSV import:

    order_id,customer,sku,qty,priority,due_min
    A1001,Acme,SKU-0042,3,high,30
    A1001,Acme,SKU-0107,1,high,30      <- a second line of the same order
"""
import csv
import io
from dataclasses import dataclass, field

PRIORITIES = {"urgent": 0, "high": 1, "normal": 2, "low": 3}
STATUSES = ["waiting", "queued", "picking", "on pre-wrap STP", "wrapping", "waiting for truck", "shipped", "cancelled"]
AT_RISK_S = 600  # an unshipped order due within 10 minutes is "at risk"
RELEASE_AHEAD = 2  # keep about this many pick tasks queued per picker; later orders stay re-prioritisable


@dataclass
class Order:
    id: str
    customer: str
    lines: list  # [(sku, qty)]
    priority: str
    due: float  # simulated seconds
    created: float
    source: str = "random"
    status: str = "waiting"
    task: int = None
    times: dict = field(default_factory=dict)  # status -> time it happened
    note: str = ""

    def json(self, now):
        late = (self.times.get("shipped", now) > self.due) and self.status != "cancelled"
        return {"id": self.id, "customer": self.customer, "lines": [[s, q] for s, q in self.lines],
                "priority": self.priority, "due": round(self.due), "created": round(self.created),
                "status": self.status, "task": self.task, "source": self.source, "note": self.note,
                "times": {k: round(v) for k, v in self.times.items()},
                "late": late, "at_risk": not late and self.status not in ("shipped", "cancelled")
                and self.due - now < AT_RISK_S}


class OrderBook:
    def __init__(self, sim):
        self.sim = sim
        self.orders = {}  # id -> Order, in arrival order
        self.next_id = 1
        # one SKU per storage location, numbered along the racks
        self.sku_of = {loc: f"SKU-{i + 1:04d}" for i, loc in enumerate(sorted(sim.stock))}
        self.loc_of = {sku: loc for loc, sku in self.sku_of.items()}

    # ---- making orders ----------------------------------------------------
    def add(self, lines, customer="", priority="normal", due_in=None, order_id=None, source="manual"):
        sim = self.sim
        if priority not in PRIORITIES:
            raise ValueError(f"priority must be one of {', '.join(PRIORITIES)}")
        for sku, qty in lines:
            if sku not in self.loc_of:
                raise ValueError(f"unknown item {sku}")
            if qty < 1:
                raise ValueError("quantity must be at least 1")
        oid = order_id or f"O{self.next_id:05d}"
        self.next_id += 1
        if oid in self.orders:
            raise ValueError(f"order {oid} already exists")
        due_in = due_in if due_in is not None else sim.cfg.get("order_due_min", 60) * 60
        order = Order(oid, customer or "walk-in", list(lines), priority, sim.time + due_in, sim.time, source)
        order.times["received"] = sim.time
        self.orders[oid] = order
        return order

    def add_random(self):
        """Random demand: 1 to 3 lines, mostly normal priority."""
        sim, rng = self.sim, self.sim.rng
        have = [loc for loc in sim.stock if sim.stock[loc] - sim.reserved[loc] > 0]
        if not have:
            return None
        lines = [(self.sku_of[loc], rng.randint(1, 3)) for loc in rng.sample(have, min(len(have), rng.randint(1, 3)))]
        priority = rng.choices(list(PRIORITIES), weights=[1, 3, 12, 4])[0]
        due = {"urgent": 15, "high": 30, "normal": 60, "low": 120}[priority] * 60
        return self.add(lines, rng.choice(["Acme", "Globex", "Initech", "Umbrella", "Stark", "Wayne"]),
                        priority, due, source="random")

    def import_csv(self, text):
        """Returns (orders added, list of problems). Lines with the same order_id form one order."""
        rows, problems = {}, []
        reader = csv.DictReader(io.StringIO(text.strip()))
        need = {"order_id", "sku", "qty"}
        if not reader.fieldnames or not need <= {f.strip() for f in reader.fieldnames}:
            return [], ["The first row must be a header with at least: order_id, sku, qty "
                        "(optional: customer, priority, due_min)."]
        for n, row in enumerate(reader, start=2):
            row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
            try:
                qty = int(row["qty"])
            except ValueError:
                problems.append(f"line {n}: qty '{row['qty']}' is not a whole number")
                continue
            o = rows.setdefault(row["order_id"], {"customer": row.get("customer", ""), "lines": [],
                                                  "priority": (row.get("priority") or "normal").lower(),
                                                  "due": row.get("due_min", "")})
            o["lines"].append((row["sku"].upper(), qty))
        added = []
        for oid, o in rows.items():
            try:
                due = float(o["due"]) * 60 if o["due"] else None
                added.append(self.add(o["lines"], o["customer"], o["priority"], due, oid, source="import"))
            except ValueError as e:
                problems.append(f"order {oid}: {e}")
        return added, problems

    def set_priority(self, oid, priority):
        order = self.orders.get(oid)
        if order is None or priority not in PRIORITIES:
            return False
        order.priority = priority
        return True

    def assign(self, oid, robot):
        """Pick this order now, on its own pallet, with the chosen picker (Step 7)."""
        order = self.orders.get(oid)
        if order is None or order.status != "waiting":
            raise ValueError("only a waiting order can be assigned")
        if not self.can_reserve(order):
            raise ValueError(f"not enough stock for {oid} yet")
        task = self.sim.add_task_for_orders([order])
        task.requested = robot
        self.sim.tasks.remove(task)
        self.sim.tasks.appendleft(task)  # straight to the front of the queue
        return task

    def cancel(self, oid):
        order = self.orders.get(oid)
        if order is None or order.status != "waiting":
            return False  # already being picked
        order.status = "cancelled"
        order.times["cancelled"] = self.sim.time
        return True

    # ---- orders -> pick tasks ---------------------------------------------
    def release(self):
        """Batch waiting orders into pick tasks: most urgent and earliest due first.

        Only a few tasks are queued ahead of the pickers, so a priority change made
        now still counts for orders that haven't been released yet."""
        sim = self.sim
        pickers = sum(1 for r in sim.robots if r.role == "picker")
        lo, hi = sim.cfg["orders_per_task"]
        max_stops = sim.cfg["stops_per_task"][1]
        if len(sim.tasks) >= RELEASE_AHEAD * pickers or sim.tick % 10:
            return  # enough queued already (and checking twice a second is plenty)
        queue = sorted((o for o in self.orders.values() if o.status == "waiting"),
                       key=lambda o: (PRIORITIES[o.priority], o.due, o.created))
        while queue and len(sim.tasks) < RELEASE_AHEAD * pickers:
            batch, stops = [], 0
            for order in list(queue):
                if len(batch) >= hi or stops + len(order.lines) > max(max_stops, len(order.lines)) and batch:
                    continue
                if not self.can_reserve(order):
                    order.note = "waiting for stock"
                    queue.remove(order)
                    continue
                batch.append(order)
                stops += len(order.lines)
                queue.remove(order)
                if PRIORITIES[order.priority] == 0:
                    break  # urgent orders go out on their own pallet, straight away
            if not batch:
                break
            sim.add_task_for_orders(batch)

    def urgency(self, order_ids):
        """Sort key for a pallet: its most urgent order's (priority, due time)."""
        keys = [(PRIORITIES[o.priority], o.due) for o in map(self.orders.get, order_ids) if o]
        return min(keys, default=(len(PRIORITIES), float("inf")))

    def backordered(self):
        """Storage locations that waiting orders need but that are out of stock."""
        out = set()
        for o in self.orders.values():
            if o.status == "waiting" and o.note == "waiting for stock":
                for sku, _ in o.lines:
                    loc = self.loc_of[sku]
                    if self.sim.stock[loc] - self.sim.reserved[loc] <= 0:
                        out.add(loc)
        return out

    def can_reserve(self, order):
        need = {}
        for sku, qty in order.lines:
            loc = self.loc_of[sku]
            need[loc] = need.get(loc, 0) + qty
        return all(self.sim.stock[loc] - self.sim.reserved[loc] >= q for loc, q in need.items())

    # ---- following each order ---------------------------------------------
    def event(self, order_ids, status):
        for oid in order_ids:
            order = self.orders.get(oid)
            if order and order.status != "cancelled":
                order.status = status
                order.times[status] = self.sim.time
                order.note = ""

    def summary(self):
        now = self.sim.time
        out = {s: 0 for s in STATUSES}
        late = at_risk = shipped_on_time = 0
        for o in self.orders.values():
            out[o.status] += 1
            j = o.json(now)
            late += j["late"]
            at_risk += j["at_risk"]
            shipped_on_time += o.status == "shipped" and not j["late"]
        shipped = out["shipped"]
        return {"by_status": out, "late": late, "at_risk": at_risk, "total": len(self.orders),
                "on_time_pct": round(100 * shipped_on_time / shipped) if shipped else None}

    def to_csv(self):
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["order_id", "customer", "priority", "lines", "status", "received_s", "due_s",
                    "picked_s", "wrapped_s", "shipped_s", "late"])
        now = self.sim.time
        for o in self.orders.values():
            j = o.json(now)
            w.writerow([o.id, o.customer, o.priority, " ".join(f"{s}x{q}" for s, q in o.lines), o.status,
                        j["times"].get("received", ""), j["due"], j["times"].get("on pre-wrap STP", ""),
                        j["times"].get("waiting for truck", ""), j["times"].get("shipped", ""), j["late"]])
        return buf.getvalue()
