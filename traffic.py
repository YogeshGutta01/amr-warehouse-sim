"""Traffic control with cell reservations.

Rule: a robot may only drive into a cell it has reserved, and a cell has at
most one owner. A robot owns the cell it is on, plus the next cell while it
drives into it. That alone makes collisions impossible.

It does not stop deadlock: two robots that each want the other's cell will
wait forever. The fleet manager (sim.py) breaks that by re-planning a robot
around the cells others hold after it has waited a little while.
"""


class Traffic:
    def __init__(self):
        self.owner = {}  # cell -> robot

    def reserve(self, robot, cell):
        holder = self.owner.get(cell)
        if holder is None or holder is robot:
            self.owner[cell] = robot
            return True
        return False

    def release(self, robot, cell):
        if self.owner.get(cell) is robot:
            del self.owner[cell]

    def held_by_others(self, robot):
        return {cell for cell, holder in self.owner.items() if holder is not robot}
