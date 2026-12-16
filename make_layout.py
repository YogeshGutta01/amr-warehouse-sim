"""Build a big warehouse layout from a few numbers (Step 5).

Drawing a 60 x 60 map by hand is no fun, so this script writes it:

    python make_layout.py            -> layouts/big.json

Floor plan, left to right:
    inbound docks | aisle | rack | aisle | rack | ... | buffer block (middle) | ... | aisle | outbound

Every aisle has two lanes (v down, ^ up) and every band of racks has a two-lane
cross aisle (< left, > right) above and below it, with + junctions where they meet.
A storage location is an aisle cell next to a rack (the robot stops there), so
the number of locations comes from how many racks we draw.
"""
import json
import sys

from layout import Warehouse

RACK_PAIRS = 12  # racks are built in pairs of columns, with an aisle between pairs
BUFFER_PAIRS = 3  # how many of those pairs (in the middle) are buffer spots instead of racks
BAND_ROWS = 10  # rack rows between two cross aisles
BANDS = 5
OUTBOUND_COLS = 9
PALOMAT_EMPTY_DROPS = 4  # where putaway robots stack empty pallets (they feed the palomat)
PUTAWAY_ROBOTS = 9  # one parking bay each
PICKER_ROBOTS = 9
DOCK_DOORS = 20
INBOUND_LOCATIONS = 50
PRE_WRAP_STPS = 20
POST_WRAP_STPS = 10
STORAGE_LOCATIONS = 1000  # racks are trimmed from the right-hand end to hit this exactly


def spread(items, n):
    """Pick n items spread evenly through the list."""
    return [items[round(i * (len(items) - 1) / max(1, n - 1))] for i in range(n)]


def build():
    pairs = RACK_PAIRS
    first_buffer = (pairs - BUFFER_PAIRS) // 2
    cols = 5 + 2 * (pairs + 1) + 2 * pairs + 2 + OUTBOUND_COLS
    rows = 2 + BANDS * (BAND_ROWS + 2) + 1
    g = [["." for _ in range(cols)] for _ in range(rows)]

    # columns: 2 lanes, then a pair of racks, then 2 lanes, ...
    lane_cols, rack_cols = [], []
    c = 5  # columns 0-4: dock wall, floor, two columns of inbound locations, floor
    for p in range(pairs + 1):
        lane_cols.append((c, c + 1))
        c += 2
        if p < pairs:
            rack_cols.append(((c, c + 1), first_buffer <= p < first_buffer + BUFFER_PAIRS))
            c += 2
    aisle_end = c  # first column after the racks

    band_rows = []
    mid = None
    r = 2
    for b in range(BANDS):
        band_rows.append(range(r, r + BAND_ROWS))
        r += BAND_ROWS + 2
    mid = band_rows[BANDS // 2]
    cross_rows = [(0, 1)] + [(br[-1] + 1, br[-1] + 2) for br in band_rows]

    for br in band_rows:
        for r in br:
            for (a, b) in lane_cols:
                g[r][a], g[r][b] = "v", "^"  # keep right: down on the left lane, up on the right
            for (a, b), is_buffer in rack_cols:
                g[r][a] = g[r][b] = "B" if is_buffer else "#"
    for top, bottom in cross_rows:
        for c in range(5, aisle_end):
            g[top][c], g[bottom][c] = "<", ">"
        for (a, b) in lane_cols:
            for c in (a, b):
                g[top][c] = g[bottom][c] = "+"

    # inbound (left): truck dock doors D in the wall, and inbound pallet locations I
    # in front of them, where trucks are unloaded and putaway robots collect from
    in_rows = [r for br in band_rows for r in br]
    for r in spread(in_rows, DOCK_DOORS):
        g[r][0] = "D"
    for r in spread(in_rows, INBOUND_LOCATIONS // 2):  # two columns of locations
        g[r][2] = g[r][3] = "I"

    # outbound (right): pre-wrap STPs, the wrapper, post-wrap STPs
    o = aisle_end + 1
    for r in spread(in_rows, PRE_WRAP_STPS // 2):
        g[r][o + 1] = g[r][o + 2] = "W"
    wrap_row = mid[-1] + 1  # a cross-aisle row, clear of the STPs
    g[wrap_row][o + 3] = "X"
    for c in (o + 4, o + 5, o + 6):
        g[wrap_row][c] = "="
    g[wrap_row][o + 7] = "Y"
    for r in spread(in_rows, POST_WRAP_STPS):
        g[r][cols - 1] = "Z"

    # the palomat (Step 8): an empty-pallet dispenser in the outbound area, with the
    # empty-pallet drop locations above and below it. Pickers collect an empty pallet
    # here before each pick task; putaway robots bring emptied pallets back.
    centre = mid[BAND_ROWS // 2]
    free = lambda r: all(g[r][c] == "." for c in range(o + 3, o + 9))
    pr = min((r for r in range(2, rows - 3) if free(r) and free(r - 2) and free(r + 2)),
             key=lambda r: abs(r - centre))
    g[pr][o + 5] = "M"
    for c in (o + 4, o + 6)[:PALOMAT_EMPTY_DROPS // 2]:
        g[pr - 2][c] = g[pr + 2][c] = "E"

    # parking bays for putaway and picker robots in the middle of the aisles:
    # in the middle row of the middle band, rack cells become bays, so a parked
    # robot sits beside the lane, not in it, and is never far from any job
    bay_row = mid[BAND_ROWS // 2]
    bays = [(bay_row, c) for (a, b), is_buffer in rack_cols if not is_buffer for c in (a, b)]
    for (r, c), ch in zip(bays, "u" * PUTAWAY_ROBOTS + "k" * PICKER_ROBOTS):
        g[r][c] = ch

    # along the bottom wall: wrap robots and chargers
    park = rows - 1
    spots = "CCCCC" + "rr" + "CCCCC"
    start = 12
    for i, ch in enumerate(spots):
        g[park][start + i * 2] = ch  # every other cell, so robots can reach each spot
    return ["".join(row) for row in g]


def faces(rows):
    return sum(1 for r, row in enumerate(rows) for c, ch in enumerate(row)
               if ch in "v^<>+." and any(0 <= r + dr < len(rows) and 0 <= c + dc < len(row)
                                       and rows[r + dr][c + dc] == "#"
                                       for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1))))


def trim(rows):
    """Remove rack rows from the right-most rack pair, bottom first, until the
    number of storage locations is exactly STORAGE_LOCATIONS. The space left
    over becomes open floor."""
    g = [list(r) for r in rows]
    last_rack = max(c for row in g for c, ch in enumerate(row) if ch == "#")
    for r in range(len(g) - 1, -1, -1):
        if faces(["".join(x) for x in g]) <= STORAGE_LOCATIONS:
            break
        if g[r][last_rack] == "#":
            g[r][last_rack] = g[r][last_rack - 1] = "."
    # fine-tune: single rack cells, keeping a change only if it doesn't undershoot
    for r in range(len(g)):
        for c in range(len(g[0])):
            if faces(["".join(x) for x in g]) <= STORAGE_LOCATIONS:
                return ["".join(x) for x in g]
            if g[r][c] == "#":
                g[r][c] = "."
                if faces(["".join(x) for x in g]) < STORAGE_LOCATIONS:
                    g[r][c] = "#"
    return ["".join(x) for x in g]


def main(out="layouts/big.json"):
    base = json.load(open("layouts/two-way.json"))
    base["name"] = "Large distribution centre (1000 locations, 300 buffer)"
    base["map"] = trim(build())
    ops = base["operations"]
    ops["initial_fill"] = 0.6
    ops["battery_per_cell"] = 0.1  # long trips: robots need bigger batteries than the small demo
    ops["pallets_per_truck"] = 20
    ops["truck_every_s"] = 240
    ops["initial_fill"] = 0.9  # storage starts nearly full...
    ops["initial_buffer_fill"] = 0.4  # ...so some pallets start in the buffer (Step 7)
    ops["order_mode"] = "orders"  # work from customer orders (Step 6)
    ops["order_every_s"] = 10
    ops["order_due_min"] = 60
    ops["palomat_capacity"] = 30  # empty pallets the palomat holds (Step 8)
    ops["palomat_start"] = 20
    ops["empty_stack"] = 15  # empty pallets per drop location
    base["legend"]["M"] = "palomat: empty-pallet dispenser for pickers"
    base["legend"]["E"] = "empty-pallet drop location (feeds the palomat)"
    base["legend"]["D"] = "truck dock door (in the wall)"
    base["legend"]["I"] = "inbound pallet location: trucks unload here"
    with open(out, "w") as f:
        json.dump(base, f, indent=2)
        f.write("\n")
    wh = Warehouse(out)
    n = lambda ch: len(wh.cells_of.get(ch, []))
    print(f"{out}: {wh.cols} x {wh.rows} cells, {len(wh.rack_faces)} storage locations, "
          f"{n('B')} buffer, {n('D')} dock doors, {n('I')} inbound locations, "
          f"{n('W')} pre-wrap STPs, {n('Z')} post-wrap STPs")


if __name__ == "__main__":
    main(*sys.argv[1:2])
