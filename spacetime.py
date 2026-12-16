"""Step 3: space-time planning (also called "cooperative A*").

In Step 2 each robot planned as if it were alone, then reacted when it
bumped into someone: wait, then detour. That works, but robots waste time
waiting, and two robots can meet nose to nose in a narrow aisle.

Here each robot plans in SPACE and TIME. Time is cut into ticks (one tick =
the time to drive one cell). A plan says where the robot will be at every
tick, and those (cell, tick) pairs go into a shared reservation table. The
next robot to plan treats the reserved pairs as walls *at that moment only*,
so it can drive through a cell after another robot has left it, or wait a
tick to let it pass.

The search is ordinary A*, except a "state" is (cell, tick) instead of
just cell, and "wait here one tick" is a legal move.
"""
import heapq
from collections import defaultdict

from pathfinding import manhattan


class ReservationTable:
    def __init__(self):
        self.cells = {}  # (cell, tick) -> robot that will be there
        self.edges = {}  # (from_cell, to_cell, tick) -> robot making that move
        self.keys = defaultdict(list)  # robot -> its keys, so it can clear them

    def clear(self, robot):
        for table, key in self.keys.pop(robot, []):
            if table.get(key) is robot:
                del table[key]

    def is_free(self, robot, cell, tick):
        holder = self.cells.get((cell, tick))
        return holder is None or holder is robot

    def swap_free(self, robot, frm, to, tick):
        """A move frm -> to is illegal if someone else goes to -> frm at the same time
        (they would drive through each other)."""
        holder = self.edges.get((to, frm, tick))
        return holder is None or holder is robot

    def reserve(self, robot, path, start_tick, hold=0):
        """path[i] is where robot is at start_tick + i. Also keep the last
        cell for `hold` more ticks (loading, charging, parking)."""
        self.clear(robot)
        mine = self.keys[robot]
        cells = list(path) + [path[-1]] * hold
        for i, cell in enumerate(cells):
            key = (cell, start_tick + i)
            self.cells[key] = robot
            mine.append((self.cells, key))
            if i:
                edge = (cells[i - 1], cell, start_tick + i)
                self.edges[edge] = robot
                mine.append((self.edges, edge))

    def forget_before(self, tick):
        """Drop reservations in the past so the table doesn't grow forever."""
        for robot, keys in self.keys.items():
            for table, key in keys:
                if key[-1] < tick and table.get(key) is robot:  # key[-1] is the tick
                    del table[key]
            self.keys[robot] = [(table, key) for table, key in keys if key[-1] >= tick]


def plan(warehouse, table, robot, start, goal, start_tick, avoid=(), horizon=200):
    """Space-time A*. Returns the cell for every tick from start to goal
    (a repeated cell means "wait"), or None if nothing fits in `horizon` ticks."""
    open_heap = [(manhattan(start, goal), 0, start, start_tick)]
    came_from = {(start, start_tick): None}
    best = {(start, start_tick): 0}  # cheapest cost found so far to each (cell, tick)
    while open_heap:
        f, g, cell, tick = heapq.heappop(open_heap)
        if g > best[(cell, tick)]:
            continue  # a cheaper way here was already found
        if cell == goal:
            path, state = [], (cell, tick)
            while state is not None:
                path.append(state[0])
                state = came_from[state]
            return path[::-1]
        if tick - start_tick >= horizon:
            continue
        nt = tick + 1
        for nxt in (*warehouse.neighbors(cell), cell):  # move, or wait in place
            if (nxt in avoid or nxt in warehouse.no_through) and nxt != goal and nxt != cell:
                continue
            if not table.is_free(robot, nxt, nt) or not table.swap_free(robot, cell, nxt, nt):
                continue
            # cost: 1 per tick, plus extra for lane changes and wrong-way driving (Step 5)
            new_g = g + warehouse.move_cost(cell, nxt)
            if new_g >= best.get((nxt, nt), float("inf")):
                continue
            best[(nxt, nt)] = new_g
            came_from[(nxt, nt)] = (cell, tick)
            heapq.heappush(open_heap, (new_g + manhattan(nxt, goal), new_g, nxt, nt))
    return None
