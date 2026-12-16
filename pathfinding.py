"""Step 1 / part 2: A* path planning on the grid.

A* explores cells in order of  f = g + h :
  g = steps taken so far from the start
  h = a guess of steps left (Manhattan distance, never an overestimate)
Because h never overestimates, the first time we pop the goal we have a
shortest path.
"""
import heapq


def manhattan(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def astar(warehouse, start, goal, avoid=()):
    """Return a list of cells from start to goal, or None if unreachable.

    avoid: extra cells to treat as blocked (Step 2 uses it to plan around
    other robots). The goal itself is never avoided.
    """
    open_heap = [(manhattan(start, goal), 0, start)]  # (f, g, cell)
    came_from = {start: None}
    best_g = {start: 0}

    while open_heap:
        f, g, cell = heapq.heappop(open_heap)
        if cell == goal:
            path = []
            while cell is not None:  # walk back to the start
                path.append(cell)
                cell = came_from[cell]
            return path[::-1]
        if g > best_g[cell]:
            continue  # stale heap entry, a better route was found already
        for nxt in warehouse.neighbors(cell):
            if (nxt in avoid or nxt in warehouse.no_through) and nxt != goal:
                continue
            new_g = g + warehouse.move_cost(cell, nxt)  # 1 per step (Step 5: lanes cost more)
            if new_g < best_g.get(nxt, float("inf")):
                best_g[nxt] = new_g
                came_from[nxt] = cell
                heapq.heappush(open_heap, (new_g + manhattan(nxt, goal), new_g, nxt))
    return None
