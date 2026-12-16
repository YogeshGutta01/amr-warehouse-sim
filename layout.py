"""Step 1 / part 1: load a warehouse layout.

The warehouse is a grid. Each character in the "map" is one cell:
  .  aisle   #  rack   P  pick station   C  charger   S  robot start
We store it as a 2D list so we can ask "what is at (row, col)?".
"""
import json

BLOCKED = {"#", "=", "D"}  # D: truck dock door in the wall (Step 5)  # racks, and the wrapper machine (Step 4)
# Stations and parking spots: a robot may drive INTO one when it is the goal,
# but never through one (a pallet or a parked robot may be standing there).
NO_THROUGH = set("PCSIBWXYZukrME")  # M palomat, E empty-pallet drop (Step 8)

# Step 5: two-way aisles. An arrow cell is a one-way lane: > east, < west,
# v south, ^ north. '+' is a junction (any direction), '.' is open floor.
ARROWS = {">": (0, 1), "<": (0, -1), "v": (1, 0), "^": (-1, 0)}
AISLE = set(".+") | set(ARROWS)
LANE_CHANGE_COST = 0.5  # stepping sideways out of / into a lane
WRONG_WAY_COST = 1.0  # driving against a lane (x2 per step): only worth it to pass a stopped robot


class Warehouse:
    def __init__(self, path):
        with open(path) as f:
            data = json.load(f)
        self.name = data["name"]
        self.path = path
        # Step 4: a layout can say how busy the warehouse is
        self.orders_per_minute = data.get("orders_per_minute", 10)
        self.operations = data.get("operations", {})  # Step 4 (ops.py) settings
        self.grid = [list(row) for row in data["map"]]
        self.rows = len(self.grid)
        self.cols = len(self.grid[0])
        # Remember where the special cells are, so we can send robots there.
        self.no_through = set()
        self.cells_of = {}
        for r, row in enumerate(self.grid):
            if len(row) != self.cols:
                raise ValueError(f"row {r} has {len(row)} cells, expected {self.cols}")
            for c, ch in enumerate(row):
                self.cells_of.setdefault(ch, []).append((r, c))
                if ch in NO_THROUGH:
                    self.no_through.add((r, c))
        # Step 9: an optional point map (LM/AP points and paths, see pointmap.py).
        # With "route_on_points", robots may only drive along its paths.
        self.points = data.get("points", [])
        self.paths = data.get("paths", [])
        self.allowed = None
        if self.points and self.operations.get("route_on_points"):
            from pointmap import moves
            self.allowed = moves(self.points, self.paths)

    def in_bounds(self, cell):
        r, c = cell
        return 0 <= r < self.rows and 0 <= c < self.cols

    def is_free(self, cell):
        r, c = cell
        return self.grid[r][c] not in BLOCKED

    def neighbors(self, cell):
        """Cells a robot can move to in one step (up, down, left, right)."""
        if self.allowed is not None:  # Step 9: only along the point map's paths
            yield from self.allowed.get(tuple(cell), ())
            return
        r, c = cell
        for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nxt = (r + dr, c + dc)
            if self.in_bounds(nxt) and self.is_free(nxt):
                yield nxt

    def move_cost(self, a, b):
        """Cost of one step from cell a to cell b (Step 5).
        1 for a normal step, more for changing lane or going the wrong way."""
        d = (b[0] - a[0], b[1] - a[1])
        if d == (0, 0):
            return 1.0  # waiting a tick
        cost = 1.0
        for r, c in (a, b):
            lane = ARROWS.get(self.grid[r][c])
            if lane is None:
                continue
            if d == (-lane[0], -lane[1]):
                cost += WRONG_WAY_COST
            elif d != lane:
                cost += LANE_CHANGE_COST
        return cost

    @property
    def rack_faces(self):
        """Aisle cells right next to a rack: where a robot stops to pick an item."""
        faces = []
        for r in range(self.rows):
            for c in range(self.cols):
                if self.grid[r][c] not in AISLE:
                    continue
                for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    nb = (r + dr, c + dc)
                    if self.in_bounds(nb) and self.grid[nb[0]][nb[1]] == "#":
                        faces.append((r, c))
                        break
        return faces
