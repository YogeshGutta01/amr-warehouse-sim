"""The point map: LM points, AP points and the paths between them (Step 9).

Real AMR fleets don't drive on a grid. Their map is a graph:
  LM point  (landmark)  a point on the floor robots drive through: a junction,
                         a corner, the start of a lane
  AP point  (action)    a point where a robot DOES something: pick, put away,
                         charge, park, load the wrapper, take an empty pallet...
  path                   a line from one point to another that robots may drive
                         along: one-way (an arrow) or two-way, straight or curved

In this simulator every point sits on a grid cell, and a path is the row of cells
between its two points. (A path between points that are not in a line goes
along the row first, then the column. Its curve is only for drawing.)

A layout can carry its point map:

    "points": [{"id": "LM1", "type": "LM", "cell": [3, 5]},
               {"id": "AP7", "type": "AP", "cell": [3, 6], "action": "pick", "name": "S0042"}],
    "paths":  [{"from": "LM1", "to": "AP7", "two_way": false},
               {"from": "AP7", "to": "LM2", "two_way": false, "curve": [2.5, 7.5]}]

and "route_on_points": true in "operations" makes robots drive ONLY along paths.

generate() builds a point map from the grid that allows the same moves as the grid
lanes, except changing lane in the middle of an aisle: that happens at junctions.
"""
from layout import AISLE, ARROWS, BLOCKED, NO_THROUGH

ACTION_OF = {"I": "inbound", "B": "buffer", "W": "pre-wrap", "X": "wrapper in", "Y": "wrapper out",
             "Z": "post-wrap", "C": "charge", "u": "park", "k": "park", "r": "park", "S": "park",
             "P": "pick station", "M": "palomat", "E": "empty pallets"}
ACTIONS = sorted(set(ACTION_OF.values()) | {"pick", "drop", "wait"})
STEPS = ((-1, 0), (1, 0), (0, -1), (0, 1))


def _grid(rows):
    return [list(r) for r in rows]


def can_step(g, a, b):
    """May a robot move from cell a to the next cell b, given the lane arrows?"""
    d = (b[0] - a[0], b[1] - a[1])
    if g[a[0]][a[1]] in NO_THROUGH or g[b[0]][b[1]] in NO_THROUGH:
        return g[b[0]][b[1]] not in BLOCKED  # into or out of a station: sideways from a lane is fine
    for r, c in (a, b):
        lane = ARROWS.get(g[r][c])
        if lane is not None and lane != d:
            return False
    return g[b[0]][b[1]] not in BLOCKED


def place_names(rows):
    """The same short names the simulator uses: S0042, IN3, BUF12, PRE5, POST2, PALOMAT, EMPTY1."""
    g = _grid(rows)
    R, C = len(g), len(g[0])
    names = {}
    faces = sorted((r, c) for r in range(R) for c in range(C) if g[r][c] in AISLE
                   and any(0 <= r + dr < R and 0 <= c + dc < C and g[r + dr][c + dc] == "#" for dr, dc in STEPS))
    for i, cell in enumerate(faces, 1):
        names[cell] = f"S{i:04d}"
    for ch, prefix in (("I", "IN"), ("B", "BUF"), ("W", "PRE"), ("Z", "POST"), ("E", "EMPTY"), ("C", "CHARGER")):
        for i, cell in enumerate(sorted((r, c) for r in range(R) for c in range(C) if g[r][c] == ch), 1):
            names[cell] = f"{prefix}{i}"
    for r in range(R):
        for c in range(C):
            if g[r][c] == "M":
                names[(r, c)] = "PALOMAT"
    return names


def generate(rows, names=None):
    """A point map that matches the grid: returns (points, paths)."""
    g = _grid(rows)
    R, C = len(g), len(g[0])
    names = names or place_names(rows)
    inside = lambda r, c: 0 <= r < R and 0 <= c < C
    faces = {(r, c) for r in range(R) for c in range(C) if g[r][c] in AISLE
             and any(inside(r + dr, c + dc) and g[r + dr][c + dc] == "#" for dr, dc in STEPS)}
    stations = {(r, c) for r in range(R) for c in range(C) if g[r][c] in NO_THROUGH}

    def free_dirs(cell):
        r, c = cell
        return [(dr, dc) for dr, dc in STEPS if inside(r + dr, c + dc) and g[r + dr][c + dc] not in BLOCKED]

    nodes = set(stations) | faces
    for r in range(R):
        for c in range(C):
            ch = g[r][c]
            if ch not in AISLE:
                continue
            cell = (r, c)
            if ch == "+" or any((r + dr, c + dc) in stations for dr, dc in STEPS):
                nodes.add(cell)  # junctions, and the aisle cell in front of a station
                continue
            if ch == ".":  # open floor: a point wherever it isn't a plain straight corridor
                dirs = set(free_dirs(cell))
                if dirs not in ({(-1, 0), (1, 0)}, {(0, -1), (0, 1)}):
                    nodes.add(cell)
                continue
            # a lane cell: a point where the lane starts, ends or turns
            d = ARROWS[ch]
            ahead, behind = (r + d[0], c + d[1]), (r - d[0], c - d[1])
            if not (inside(*ahead) and g[ahead[0]][ahead[1]] == ch) or not (inside(*behind) and g[behind[0]][behind[1]] == ch):
                nodes.add(cell)

    # walk from every point in every direction it may go, to the next point
    edges = set()
    for a in nodes:
        for d in STEPS:
            prev, cur = a, (a[0] + d[0], a[1] + d[1])
            while inside(*cur) and can_step(g, prev, cur):
                if cur in nodes:
                    edges.add((a, cur))
                    break
                if cur in stations:
                    break
                prev, cur = cur, (cur[0] + d[0], cur[1] + d[1])
            # a station is a dead end: robots only go in and back out
        if a in stations:
            edges = {(x, y) for x, y in edges if x != a or (y[0] - a[0], y[1] - a[1]) in STEPS}

    # name the points: AP for stations and storage faces, LM for the rest
    points, ids = [], {}
    order = sorted(nodes)
    n_ap = n_lm = 0
    for cell in order:
        ch = g[cell[0]][cell[1]]
        if cell in stations or cell in faces:
            n_ap += 1
            pid = f"AP{n_ap}"
            p = {"id": pid, "type": "AP", "cell": list(cell),
                 "action": ACTION_OF.get(ch, "pick")}
            if names and tuple(cell) in names:
                p["name"] = names[tuple(cell)]
        else:
            n_lm += 1
            pid = f"LM{n_lm}"
            p = {"id": pid, "type": "LM", "cell": list(cell)}
        ids[cell] = pid
        points.append(p)
    paths, done = [], set()
    for a, b in sorted(edges):
        if (a, b) in done:
            continue
        two = (b, a) in edges
        done |= {(a, b), (b, a)} if two else {(a, b)}
        paths.append({"from": ids[a], "to": ids[b], "two_way": two})
    return points, paths


def path_cells(a, b):
    """The cells a path from cell a to cell b runs over: along the row, then the column."""
    cells, (r, c) = [tuple(a)], tuple(a)
    while c != b[1]:
        c += 1 if b[1] > c else -1
        cells.append((r, c))
    while r != b[0]:
        r += 1 if b[0] > r else -1
        cells.append((r, c))
    return cells


def moves(points, paths):
    """cell -> set of cells a robot may move to next, following the paths."""
    where = {p["id"]: tuple(p["cell"]) for p in points}
    out = {}
    for path in paths:
        if path["from"] not in where or path["to"] not in where:
            continue
        cells = path_cells(where[path["from"]], where[path["to"]])
        for x, y in zip(cells, cells[1:]):
            out.setdefault(x, set()).add(y)
            if path.get("two_way"):
                out.setdefault(y, set()).add(x)
    return out


def check(rows, points, paths):
    """Problems with a point map: returns (errors, warnings, unreachable point ids)."""
    g = _grid(rows)
    R, C = len(g), len(g[0])
    errors, warnings = [], []
    ids = [p["id"] for p in points]
    if len(ids) != len(set(ids)):
        errors.append("Two points have the same name.")
    where = {p["id"]: tuple(p["cell"]) for p in points}
    for p in points:
        r, c = p["cell"]
        if not (0 <= r < R and 0 <= c < C) or g[r][c] in BLOCKED:
            errors.append(f"{p['id']} is on a rack, a wall or the wrapper.")
        if p["type"] == "AP" and not p.get("action"):
            warnings.append(f"{p['id']} has no action.")
    for path in paths:
        if path["from"] not in where or path["to"] not in where:
            errors.append(f"A path goes to a point that doesn't exist ({path['from']} → {path['to']}).")
            continue
        cells = path_cells(where[path["from"]], where[path["to"]])
        if any(g[r][c] in BLOCKED for r, c in cells):
            errors.append(f"Path {path['from']} → {path['to']} runs through a rack or wall.")
    # can every point be reached from the first parking point, and get back?
    nxt = moves(points, paths)
    starts = [where[p["id"]] for p in points if p.get("action") == "park"] or list(where.values())[:1]
    seen, todo = set(starts), list(starts)
    while todo:
        cell = todo.pop()
        for n in nxt.get(cell, ()):
            if n not in seen:
                seen.add(n)
                todo.append(n)
    unreachable = [p["id"] for p in points if where[p["id"]] not in seen and p["type"] == "AP"]
    if unreachable:
        errors.append(f"{len(unreachable)} AP points can't be reached from the parking spots "
                      f"(e.g. {', '.join(unreachable[:5])}).")
    lost = [p["id"] for p in points if where[p["id"]] not in seen and p["type"] == "LM"]
    if lost:
        warnings.append(f"{len(lost)} LM points can't be reached (e.g. {', '.join(lost[:5])}): no robot will use them.")
    dead = [p["id"] for p in points if where[p["id"]] in seen and not nxt.get(where[p["id"]])]
    if dead:
        errors.append(f"{len(dead)} points have no path out: a robot would be stuck there "
                      f"(e.g. {', '.join(dead[:5])}).")
    return errors, warnings, unreachable + dead
