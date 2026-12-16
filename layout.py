"""Step 1 / part 1: load a warehouse layout.

The warehouse is a grid. Each character in the "map" is one cell:
  .  aisle   #  rack   P  pick station   C  charger   S  robot start
We store it as a 2D list so we can ask "what is at (row, col)?".
"""
import json

BLOCKED = {"#", "="}  # racks, and the wrapper machine (Step 4)
# Stations and parking spots: a robot may drive INTO one when it is the goal,
# but never through one (a pallet or a parked robot may be standing there).
NO_THROUGH = set("PCSIBWXYZukr")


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

    def in_bounds(self, cell):
        r, c = cell
        return 0 <= r < self.rows and 0 <= c < self.cols

    def is_free(self, cell):
        r, c = cell
        return self.grid[r][c] not in BLOCKED

    def neighbors(self, cell):
        """Cells a robot can move to in one step (up, down, left, right)."""
        r, c = cell
        for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nxt = (r + dr, c + dc)
            if self.in_bounds(nxt) and self.is_free(nxt):
                yield nxt

    @property
    def rack_faces(self):
        """Aisle cells right next to a rack: where a robot stops to pick an item."""
        faces = []
        for r in range(self.rows):
            for c in range(self.cols):
                if self.grid[r][c] != ".":
                    continue
                for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    nb = (r + dr, c + dc)
                    if self.in_bounds(nb) and self.grid[nb[0]][nb[1]] == "#":
                        faces.append((r, c))
                        break
        return faces
