"""Step 2: the fleet manager.  (Step 3 adds manual tasks and robot commands.
Step 4 adds a second, smarter planner: see `send` and spacetime.py.)

This file has no drawing, so it can run fast in tests. main.py draws it.

Every time step (dt seconds) the fleet manager:
  1. creates new orders  (an order: pick an item at a rack, drop it at a P)
  2. assigns waiting orders to robots      (task allocation)
  3. sends low-battery robots to a charger (battery management)
  4. moves every robot, with reservations  (traffic control)
  5. re-plans robots that have been blocked too long (deadlock breaking)
"""
import random
from collections import deque
from dataclasses import dataclass

from pathfinding import astar
from robot import BATTERY_PER_CELL, Robot
from spacetime import ReservationTable, plan
from traffic import Traffic

ROBOT_COLORS = [(40, 80, 200), (200, 60, 60), (130, 60, 180), (20, 140, 140),
                (220, 120, 20), (90, 90, 90)]
LOAD_TIME = 1.0  # seconds to pick up or drop off
LOW_BATTERY = 30.0  # below this, an idle robot goes to charge
RESERVE = 15.0  # % a robot must still have left when it reaches a charger
TRAFFIC_MARGIN = 1.5  # plan battery for 50% more driving than the shortest route
CHARGE_RATE = 8.0  # % per second on a charger
MAX_DETOUR = 8  # extra cells a blocked robot will drive to get around a robot
GIVE_UP_WAITING = 5.0  # after this many seconds stuck, accept any detour
PLANNERS = ("cooperative", "reactive")  # Step 4 default, Step 2 behaviour
HOLD_TICKS = 3  # after arriving, keep the goal cell reserved this many ticks (loading)


@dataclass
class Order:
    id: int
    pickup: tuple
    drop: tuple
    created: float
    robot: str = None  # the robot doing it
    requested: str = None  # a robot the manager picked by hand (None = auto-assign)
    urgent: bool = False
    picked: float = None
    done: float = None

    @property
    def status(self):
        if self.done is not None:
            return "done"
        if self.picked is not None:
            return "delivering"
        if self.robot:
            return "assigned"
        return "waiting"


class Simulation:
    def __init__(self, warehouse, n_robots=None, order_interval="layout", seed=1,
                 planner="cooperative"):
        if planner not in PLANNERS:
            raise ValueError(f"planner must be one of {PLANNERS}")
        self.planner = planner
        self.table = ReservationTable()  # space-time reservations (cooperative planner)
        self.wh = warehouse
        self.rng = random.Random(seed)
        self.traffic = Traffic()
        self.robots = self.make_robots(warehouse, n_robots)
        for robot in self.robots:
            self.traffic.reserve(robot, robot.at)
        self.pickups = warehouse.rack_faces
        self.chargers = warehouse.cells_of.get("C", [])
        self.charger_user = {}  # charger cell -> robot using or heading to it
        if order_interval == "layout":  # one order every 60 / orders_per_minute seconds
            order_interval = 60 / warehouse.orders_per_minute
        self.order_interval = order_interval
        self.waiting = deque()  # orders not yet given to a robot
        self.active = []
        self.done = []
        self.time = 0.0
        self.next_order_at = 0.0
        self.next_id = 1
        self.charges = 0

    def make_robots(self, warehouse, n_robots=None):
        homes = warehouse.cells_of["S"][:n_robots]
        return [Robot(f"AMR-{i + 1}", cell, ROBOT_COLORS[i % len(ROBOT_COLORS)])
                for i, cell in enumerate(homes)]

    # 1. orders ------------------------------------------------------------
    def add_order(self, pickup=None, drop=None, robot=None, urgent=False):
        """Create an order. Step 3: the dashboard can choose the pickup, the
        drop station, a specific robot, and mark it urgent (front of the queue)."""
        order = Order(self.next_id, tuple(pickup or self.rng.choice(self.pickups)),
                      tuple(drop or self.rng.choice(self.wh.cells_of["P"])), self.time,
                      requested=robot, urgent=urgent)
        self.next_id += 1
        if urgent:
            self.waiting.appendleft(order)
        else:
            self.waiting.append(order)
        return order

    def cancel_order(self, order_id):
        """Only orders no robot has started can be cancelled."""
        for order in self.waiting:
            if order.id == order_id:
                self.waiting.remove(order)
                return True
        return False

    # 2. task allocation ---------------------------------------------------
    def available(self, robot):
        return robot.state == "idle" and robot.battery >= self.low_battery() and not robot.paused

    def low_battery(self):
        """Below this %, a robot takes no new work and goes to charge."""
        return LOW_BATTERY

    def route_len(self, a, b):
        path = astar(self.wh, a, b)
        return len(path) - 1 if path else None

    def assign_orders(self):
        """Greedy: oldest order first, to the free robot with the shortest route.

        A robot only takes a job if it can finish it AND still reach a charger
        with RESERVE % left, so no robot ever runs flat in an aisle.
        An order the manager pinned to one robot waits for that robot only.
        """
        for order in list(self.waiting):
            if not any(self.available(r) for r in self.robots):
                return  # every robot is busy; orders keep waiting
            job = self.route_len(order.pickup, order.drop)
            to_charger = min(self.route_len(order.drop, c) for c in self.chargers)
            best, best_len = None, None
            for robot in self.robots:
                if not self.available(robot):
                    continue
                if order.requested and robot.name != order.requested:
                    continue
                to_pickup = self.route_len(robot.next or robot.at, order.pickup)
                if to_pickup is None:
                    continue
                need = (to_pickup + job + to_charger + 1) * BATTERY_PER_CELL * TRAFFIC_MARGIN + RESERVE
                if robot.battery < need:
                    continue
                if best is None or to_pickup < best_len:
                    best, best_len = robot, to_pickup
            if best is None:
                continue  # no robot can take this one yet; try the next order
            self.waiting.remove(order)
            self.active.append(order)
            order.robot = best.name
            best.order = order
            best.state = "to_pickup"
            self.send(best, order.pickup)

    # planning: how a robot gets its route ---------------------------------
    @property
    def tick(self):
        """Space-time planning counts time in ticks: one tick = time to drive one cell."""
        return int(self.time * self.robots[0].speed + 1e-9)

    def send(self, robot, goal, extra_avoid=(), hold=HOLD_TICKS):
        """Give a robot a route to goal. Returns False if there is none.

        reactive (Step 2): plan as if alone; traffic.py makes it wait if blocked.
        cooperative (Step 4): plan in space AND time around the routes other
        robots have already booked in the reservation table, then book ours.
        """
        if self.planner == "reactive":
            return robot.go_to(self.wh, goal, avoid=extra_avoid)
        start = robot.next or robot.at
        start_tick = self.tick + (1 if robot.next else 0)
        # robots standing still (parked, loading, charging) are treated as walls
        parked = {r.at for r in self.robots if r is not robot and r.arrived}
        path = plan(self.wh, self.table, robot, start, goal, start_tick,
                    avoid=parked | set(extra_avoid))
        if path is None:  # nothing fits in time: fall back to a plain route
            self.table.clear(robot)
            return robot.go_to(self.wh, goal, avoid=extra_avoid)
        self.table.reserve(robot, path, start_tick, hold=hold)
        robot.path = path[1:]
        robot.waited = 0.0
        robot.hold = 0.0
        return True

    # 3. battery -----------------------------------------------------------
    # manager commands (from the dashboard) ----------------------------------
    def command(self, robot, action):
        """Returns a short message saying what happened."""
        if action == "pause":
            robot.paused = True
            return f"{robot.name} paused"
        if action == "resume":
            robot.paused = False
            return f"{robot.name} resumed"
        if robot.state != "idle":
            return f"{robot.name} is busy ({robot.state}); try again when it is idle"
        if action == "charge":
            if self.send_to_charger(robot):
                return f"{robot.name} going to charge"
            return "no charger free right now"
        if action == "home":
            self.send(robot, robot.home)
            return f"{robot.name} going home"
        return f"unknown action {action}"

    def send_to_charger(self, robot):
        free = [c for c in self.chargers if c not in self.charger_user]
        if not free:
            return False
        here = robot.next or robot.at
        charger = min(free, key=lambda c: abs(c[0] - here[0]) + abs(c[1] - here[1]))
        if self.send(robot, charger):
            self.charger_user[charger] = robot
            robot.state = "to_charger"
            return True
        return False

    def release_charger(self, robot):
        for cell, user in list(self.charger_user.items()):
            if user is robot:
                del self.charger_user[cell]

    # each robot's job, as a small state machine -----------------------------
    def update_task(self, robot, dt):
        if robot.state == "idle":
            if robot.battery < self.low_battery() and self.send_to_charger(robot):
                pass  # on its way to charge
            elif robot.arrived and robot.at != robot.home:
                self.send(robot, robot.home)
        elif robot.state == "to_pickup" and robot.arrived:
            robot.state, robot.timer = "loading", LOAD_TIME
        elif robot.state == "loading":
            robot.timer -= dt
            if robot.timer <= 0:
                robot.order.picked = self.time
                robot.state = "to_drop"
                self.send(robot, robot.order.drop)
        elif robot.state == "to_drop" and robot.arrived:
            robot.state, robot.timer = "unloading", LOAD_TIME
        elif robot.state == "unloading":
            robot.timer -= dt
            if robot.timer <= 0:
                robot.order.done = self.time
                self.active.remove(robot.order)
                self.done.append(robot.order)
                robot.order = None
                robot.state = "idle"
        elif robot.state == "to_charger" and robot.arrived:
            robot.state = "charging"
            self.charges += 1
        elif robot.state == "charging":
            robot.battery = min(100.0, robot.battery + CHARGE_RATE * dt)
            if robot.battery >= 100.0:
                self.release_charger(robot)
                robot.state = "idle"

    # 5. deadlock breaking ---------------------------------------------------
    def unblock(self, robot):
        """A robot blocked for a while plans a route around the robots in its way.

        If that route is much longer, it keeps waiting instead: the blocker
        will usually move soon, and long detours waste time and battery.
        But two robots nose to nose in a one-wide aisle will never move, so
        once a robot has been stuck for GIVE_UP_WAITING seconds it takes any
        route it can find.
        """
        if robot.path and robot.next is None and robot.waited > robot.patience:
            if self.planner == "cooperative":
                # someone is off schedule: re-plan from now, around robots where they stand
                self.send(robot, robot.goal, extra_avoid=self.traffic.held_by_others(robot))
                robot.patience = self.rng.uniform(0.5, 2.0)
                return
            detour = astar(self.wh, robot.at, robot.goal,
                           avoid=self.traffic.held_by_others(robot))
            limit = MAX_DETOUR if robot.stuck < GIVE_UP_WAITING else float("inf")
            if detour and len(detour) - 1 <= len(robot.path) + limit:
                robot.path = detour[1:]
            robot.waited = 0.0
            # random patience so two stuck robots don't re-plan in lockstep
            robot.patience = self.rng.uniform(0.5, 2.0)

    def step(self, dt):
        self.time += dt
        if self.order_interval and self.time >= self.next_order_at:
            self.add_order()
            self.next_order_at += self.order_interval
        self.assign_orders()
        if self.tick % 20 == 0:
            self.table.forget_before(self.tick - 1)
        for robot in self.robots:
            if robot.paused:  # stopped by the manager: holds its cell, does nothing
                continue
            self.update_task(robot, dt)
            robot.update(dt, self.traffic)
            self.unblock(robot)

    # stats ------------------------------------------------------------------
    def stats(self):
        times = [o.done - o.created for o in self.done]
        return {
            "time": self.time,
            "done": len(self.done),
            "waiting": len(self.waiting),
            "active": len(self.active),
            "avg_order_s": sum(times) / len(times) if times else 0.0,
            "charges": self.charges,
            "wait_s": sum(r.total_wait for r in self.robots),
            "distance": sum(r.distance for r in self.robots),
            "per_min": len(self.done) / self.time * 60 if self.time else 0.0,
        }
