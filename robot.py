"""A robot that follows a path, one reserved cell at a time.

Step 1: plan on a grid, move smoothly at `speed` cells per second.
Step 2 adds:
  - traffic: before driving into a cell the robot must reserve it, so two
    robots can never be in the same cell (see traffic.py)
  - a battery that drains as it drives and refills at a charger
  - a task state ("idle", "to_pickup", "charging", ...) used by the fleet manager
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
        self.battery = max(0.0, self.battery - BATTERY_IDLE_PER_S * dt)
        if self.next is None:
            if not self.path:
                return
            if not traffic.reserve(self, self.path[0]):
                self.waited += dt  # someone is there: wait
                self.stuck += dt
                return
            self.next = self.path.pop(0)
            self.waited = 0.0
            self.stuck = 0.0

        ty, tx = self.next
        dx, dy = tx - self.x, ty - self.y
        dist = math.hypot(dx, dy)
        step = self.speed * dt
        if dist <= step:  # arrived in the next cell: free the one behind us
            self.x, self.y = float(tx), float(ty)
            self.distance += dist
            traffic.release(self, self.at)
            self.at, self.next = self.next, None
        else:
            self.x += dx / dist * step
            self.y += dy / dist * step
            self.distance += step
        self.battery = max(0.0, self.battery - BATTERY_PER_CELL * min(dist, step))
