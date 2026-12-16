"""Step 2: the fleet manager.  (Step 3 adds manual tasks and robot commands.)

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
from traffic import Traffic

ROBOT_COLORS = [(40, 80, 200), (200, 60, 60), (130, 60, 180), (20, 140, 140),
                (220, 120, 20), (90, 90, 90)]
LOAD_TIME = 1.0  # seconds to pick up or drop off
LOW_BATTERY = 30.0  # below this, an idle robot goes to charge
RESERVE = 15.0  # % a robot must still have left when it reaches a charger
CHARGE_RATE = 8.0  # % per second on a charger
MAX_DETOUR = 8  # extra cells a blocked robot will drive to get around a robot
GIVE_UP_WAITING = 5.0  # after this many seconds stuck, accept any detour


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
    def __init__(self, warehouse, n_robots=None, order_interval=6.0, seed=1):
        self.wh = warehouse
        self.rng = random.Random(seed)
        self.traffic = Traffic()
        homes = warehouse.cells_of["S"][:n_robots]
        self.robots = [Robot(f"AMR-{i + 1}", cell, ROBOT_COLORS[i % len(ROBOT_COLORS)])
                       for i, cell in enumerate(homes)]
        for robot in self.robots:
            self.traffic.reserve(robot, robot.at)
        self.pickups = warehouse.rack_faces
        self.chargers = warehouse.cells_of.get("C", [])
        self.charger_user = {}  # charger cell -> robot using or heading to it
        self.order_interval = order_interval
        self.waiting = deque()  # orders not yet given to a robot
        self.active = []
        self.done = []
        self.time = 0.0
        self.next_order_at = 0.0
        self.next_id = 1
        self.charges = 0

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
        return robot.state == "idle" and robot.battery >= LOW_BATTERY and not robot.paused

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
                need = (to_pickup + job + to_charger + 1) * BATTERY_PER_CELL + RESERVE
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
            best.go_to(self.wh, order.pickup)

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
            robot.go_to(self.wh, robot.home)
            return f"{robot.name} going home"
        return f"unknown action {action}"

    def send_to_charger(self, robot):
        free = [c for c in self.chargers if c not in self.charger_user]
        if not free:
            return False
        here = robot.next or robot.at
        charger = min(free, key=lambda c: abs(c[0] - here[0]) + abs(c[1] - here[1]))
        if robot.go_to(self.wh, charger):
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
            if robot.battery < LOW_BATTERY and self.send_to_charger(robot):
                pass  # on its way to charge
            elif robot.arrived and robot.at != robot.home:
                robot.go_to(self.wh, robot.home)
        elif robot.state == "to_pickup" and robot.arrived:
            robot.state, robot.timer = "loading", LOAD_TIME
        elif robot.state == "loading":
            robot.timer -= dt
            if robot.timer <= 0:
                robot.order.picked = self.time
                robot.state = "to_drop"
                robot.go_to(self.wh, robot.order.drop)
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
            "per_min": len(self.done) / self.time * 60 if self.time else 0.0,
        }
