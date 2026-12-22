"""yogi's site, traced from a photo of the real map (Step 11b).

    python3 make_site.py        -> layouts/site.json

The photo shows a tall building:
  - at the top left, a dock and wrap corner above the racks: dock doors, inbound
    locations, two wrappers with their pre-wrap and post-wrap STPs, the H bots' parking
  - a two-way road across the top and across the bottom of the racks
  - two blocks of long vertical rack rows (upper and lower), split by a two-way cross aisle
  - denser lanes in the upper block, left of centre: the buffer
  - a two-way side road down the left, with chargers, parking and the palomat beside it
Every aisle between two rack rows has one lane down and one lane up, so robots can pass.
The layout also carries a generated LM / action point map, and robots drive only on it.
"""
import json
import sys

import pointmap
from layout import Warehouse

PAIRS = 14  # rack pairs (double rack rows) across the building
BUFFER_PAIRS = (4, 5)  # these pairs are buffer lanes in the upper block
BLOCK_ROWS = 34  # rows in each rack block
LEFT = 7  # columns of the left strip: stations, then the side road (cols 5, 6)
HEAD = 9  # rows of the dock and wrap corner above the top road


def build():
    cols = LEFT + 2 * (PAIRS + 1) + 2 * PAIRS
    top_road = HEAD
    upper = range(top_road + 2, top_road + 2 + BLOCK_ROWS)
    cross = upper[-1] + 1
    lower = range(cross + 2, cross + 2 + BLOCK_ROWS)
    bottom_road = lower[-1] + 1
    rows = bottom_road + 3
    g = [["." for _ in range(cols)] for _ in range(rows)]

    lane_cols, rack_cols, c = [(5, 6)], [], LEFT
    for p in range(PAIRS + 1):
        lane_cols.append((c, c + 1))
        c += 2
        if p < PAIRS:
            rack_cols.append(((c, c + 1), p))
            c += 2

    for block, is_upper in ((upper, True), (lower, False)):
        for r in block:
            for a, b in lane_cols:
                g[r][a], g[r][b] = "v", "^"
            for (a, b), p in rack_cols:
                g[r][a] = g[r][b] = "B" if (is_upper and p in BUFFER_PAIRS) else "#"
    for top in (top_road, cross, bottom_road):
        for c in range(5, cols):
            g[top][c], g[top + 1][c] = "<", ">"
        for a, b in lane_cols:
            g[top][a] = g[top][b] = g[top + 1][a] = g[top + 1][b] = "+"

    # the dock and wrap corner (top left)
    for c in range(2, 24, 2):
        g[0][c] = "D"  # 11 dock doors in the top wall
    for c in range(1, 26):
        g[2][c] = g[3][c] = "I"  # 50 inbound locations
    for c in range(28, 38):
        g[2][c] = "Z"  # 10 post-wrap STPs
    for x in (28, 36):  # two wrappers: infeed X, body, outfeed Y
        g[5][x], g[5][x + 1], g[5][x + 2], g[5][x + 3], g[5][x + 4] = "X", "=", "=", "=", "Y"
    for c in range(22, 42):
        g[7][c] = "W"  # 20 pre-wrap STPs
    g[5][44] = g[5][46] = "r"  # H bot parking

    # the left strip: parking pockets, chargers, palomat and empty-pallet drops
    for i, r in enumerate(range(upper[2], upper[2] + 9 * 3, 3)):
        g[r][1] = "u"  # AP bots
    for i, r in enumerate(range(lower[2], lower[2] + 9 * 3, 3)):
        g[r][1] = "k"  # L bots
    for r in list(range(upper[4], upper[4] + 5 * 5, 5)) + list(range(lower[4], lower[4] + 5 * 5, 5)):
        g[r][3] = "C"  # 10 chargers
    g[cross][2] = "M"
    g[cross - 2][2] = g[cross + 2][2] = g[cross - 2][3] = g[cross + 3][3] = "E"
    return ["".join(row) for row in g]


def main(out="layouts/site.json"):
    base = json.load(open("layouts/big.json"))
    base["name"] = "My site (traced from the map photo)"
    base["map"] = build()
    base.pop("points", None)
    base.pop("paths", None)
    with open(out, "w") as f:
        json.dump(base, f)
    points, paths = pointmap.generate(base["map"])
    base["points"], base["paths"] = points, paths
    base["operations"]["route_on_points"] = True
    import layout_tools  # writes one point or path per line, like the editor does
    res = layout_tools.save(out.split("/")[-1].removesuffix(".json"), base)
    if not res["ok"]:
        sys.exit(res["errors"])
    wh = Warehouse(out)
    n = lambda ch: len(wh.cells_of.get(ch, []))
    print(f"{out}: {wh.cols} x {wh.rows} cells, {len(wh.rack_faces)} storage locations, {n('B')} buffer, "
          f"{n('D')} doors, {n('I')} inbound, {n('W')} pre-wrap, {n('Z')} post-wrap, {n('X')} wrappers, "
          f"{n('C')} chargers; {len(points)} points, {len(paths)} paths; warnings: {res['warnings']}")


if __name__ == "__main__":
    main(*sys.argv[1:2])
