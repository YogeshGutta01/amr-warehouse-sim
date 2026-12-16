"""A robot that follows a path, one reserved cell at a time.

Step 1: plan on a grid, move smoothly at `speed` cells per second.
Step 2 adds:
  - traffic: before driving into a cell the robot must reserve it, so two
    robots can never be in the same cell (see traffic.py)
  - a battery that drains as it drives and refills at a charger
  - a task state ("idle", "to_pickup", "charging", ...) used by the fleet manager
Step 4: a path may repeat a cell, meaning "wait here one tick" (see spacetime.py).
"""
import math

from pathfinding import astar

BATTERY_PER_CELL = 0.5  # % of battery used to drive one cell
BATTERY_IDLE_PER_S = 0.05  # % used per second just by being switched on


def mid(p, q):
    return ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)


def turns(p, a, b):
    """True if going p -> a -> b changes direction by 90 degrees."""
    if p is None or b is None or len({p, a, b}) < 3:
        return False
    d1, d2 = (a[0] - p[0], a[1] - p[1]), (b[0] - a[0], b[1] - a[1])
    return d1 != d2 and d1 != (-d2[0], -d2[1])


def bezier(p0, p1, p2, u):
    """Point u (0..1) along a quadratic Bezier curve. Points are (row, col);
    returns (x, y) = (col, row) like the robot's position."""
    k0, k1, k2 = (1 - u) ** 2, 2 * u * (1 - u), u ** 2
    row = k0 * p0[0] + k1 * p1[0] + k2 * p2[0]
    col = k0 * p0[1] + k1 * p1[1] + k2 * p2[1]
    return col, row


class Robot:
    def __init__(self, name, cell, color=(40, 80, 200), speed=2.0):
        self.name = name
        self.color = color
        self.home = cell  # parking spot it returns to when it has nothing to do
        self.x, self.y = float(cell[1]), float(cell[0])  # x = column, y = row
        self.speed = speed  # cells per second
        self.at = cell  # the cell it is on (or leaving)
        self.next = None  # the cell it is driving into (already reserved)
        self.path = []  # cells still to visit after `next`
        self.distance = 0.0
        self.battery = 100.0
        self.state = "idle"
        self.order = None
        self.timer = 0.0  # seconds left for loading / unloading
        self.waited = 0.0  # seconds blocked since we last tried a new route
        self.stuck = 0.0  # seconds blocked in total since we last moved
        self.patience = 1.0  # how long to wait before planning around the block
        self.paused = False  # set by the manager from the dashboard
        self.hold = 0.0  # time spent so far on a planned wait
        self.total_wait = 0.0  # seconds blocked by other robots, ever (for stats)
        self.battery_per_cell = BATTERY_PER_CELL  # a layout can change this (bigger batteries)
        self.came_from = None  # the cell before `at` (Step 5: used to draw curves)

    @property
    def cell(self):
        return self.at

    @property
    def goal(self):
        if self.path:
            return self.path[-1]
        return self.next

    @property
    def arrived(self):
        """Not moving and nothing left to drive."""
        return self.next is None and not self.path

    def go_to(self, warehouse, goal, avoid=()):
        """Plan a path to goal. Returns False (and keeps the old path) if none exists."""
        start = self.next or self.at  # if mid-move, plan from the cell we are entering
        path = astar(warehouse, start, goal, avoid)
        if path is None:
            return False
        self.path = path[1:]  # drop the cell we are on / entering
        self.waited = 0.0
        return True

    @property
    def pose(self):
        """Where to DRAW the robot (Step 5): like (x, y), but corners are rounded.

        The robot still moves cell to cell (that's what reservations need), but
        when the path turns, we draw it on a curve that starts half a cell
        before the corner and ends half a cell after it: a quadratic Bezier
        curve with the corner cell as its control point.
        """
        if self.next is None:
            return self.x, self.y
        a, b = self.at, self.next
        f = 1 - math.hypot(b[1] - self.x, b[0] - self.y)  # 0..1 along this cell-to-cell step
        after = self.path[0] if self.path and self.path[0] != b else None
        if f < 0.5 and turns(self.came_from, a, b):
            return bezier(mid(self.came_from, a), a, mid(a, b), f + 0.5)
        if f >= 0.5 and turns(a, b, after):
            return bezier(mid(a, b), b, mid(b, after), f - 0.5)
        return self.x, self.y

    def update(self, dt, traffic):
        """Drive for dt seconds. Time left over after reaching a cell is used
        for the next cell, so a robot covers exactly speed * dt cells (Step 4's
        planner relies on robots keeping to its timetable)."""
        self.battery = max(0.0, self.battery - BATTERY_IDLE_PER_S * dt)
        budget = dt
        while budget > 1e-9:
            if self.next is None:
                if not self.path:
                    return
                if self.path[0] == self.at:  # a planned "wait here one tick" (Step 4)
                    need = 1 / self.speed - self.hold
                    if budget < need:
                        self.hold += budget
                        return
                    budget -= need
                    self.hold = 0.0
                    self.path.pop(0)
                    continue
                if not traffic.reserve(self, self.path[0]):
                    self.waited += budget  # someone is there: wait
                    self.stuck += budget
                    self.total_wait += budget
                    return
                self.next = self.path.pop(0)
                self.waited = 0.0
                self.stuck = 0.0

            ty, tx = self.next
            dx, dy = tx - self.x, ty - self.y
            dist = math.hypot(dx, dy)
            if dist <= self.speed * budget:  # reach the next cell: free the one behind us
                self.x, self.y = float(tx), float(ty)
                traffic.release(self, self.at)
                self.came_from = self.at
                self.at, self.next = self.next, None
                budget -= dist / self.speed
                step = dist
            else:
                step = self.speed * budget
                self.x += dx / dist * step
                self.y += dy / dist * step
                budget = 0.0
            self.distance += step
            self.battery = max(0.0, self.battery - self.battery_per_cell * step)
