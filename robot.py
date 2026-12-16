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
                self.at, self.next = self.next, None
                budget -= dist / self.speed
                step = dist
            else:
                step = self.speed * budget
                self.x += dx / dist * step
                self.y += dy / dist * step
                budget = 0.0
            self.distance += step
            self.battery = max(0.0, self.battery - BATTERY_PER_CELL * step)
