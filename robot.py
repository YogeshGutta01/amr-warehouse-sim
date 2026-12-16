"""Step 1 / part 3: a robot that follows a path.

The simulation advances in small time steps (dt seconds). The robot moves
toward the next cell of its path at a fixed speed, so motion looks smooth
even though planning happens on a grid.
"""
import math

from pathfinding import astar


class Robot:
    def __init__(self, name, cell, speed=2.0):
        self.name = name
        self.x, self.y = float(cell[1]), float(cell[0])  # x = column, y = row
        self.speed = speed  # cells per second
        self.path = []
        self.distance = 0.0

    @property
    def cell(self):
        return (round(self.y), round(self.x))

    def go_to(self, warehouse, goal):
        path = astar(warehouse, self.cell, goal)
        if path is None:
            raise RuntimeError(f"{self.name}: no path to {goal}")
        self.path = path[1:]  # drop the cell we are already on
        return path

    @property
    def idle(self):
        return not self.path

    def update(self, dt):
        step = self.speed * dt
        while self.path and step > 0:
            ty, tx = self.path[0]
            dx, dy = tx - self.x, ty - self.y
            dist = math.hypot(dx, dy)
            if dist <= step:  # reach this waypoint, keep the leftover motion
                self.x, self.y = float(tx), float(ty)
                self.path.pop(0)
                step -= dist
                self.distance += dist
            else:
                self.x += dx / dist * step
                self.y += dy / dist * step
                self.distance += step
                step = 0
