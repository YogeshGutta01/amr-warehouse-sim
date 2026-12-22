"""Make a .ply point cloud from a layout, so it can be opened in viewer/scan.html.

This is NOT a real scan: it builds what a laser scan of the layout would roughly look like
(floor, walls, roof beams, rack uprights and beams, pallets, wrapper, chargers), with assumed
heights and a little noise. Use it to try the scan page, or as a 3D picture of a layout.

    python3 make_ply.py layouts/site.json scans/site.ply

Heights are assumed: racks 2.4 m with levels at 0.15, 0.9 and 1.65 m (as in the 3D viewer),
roof 6.5 m. One grid cell = 1 m. Z is up. Needs numpy.
"""
import json
import os
import sys

import numpy as np

RACK_H, LEVELS, ROOF = 2.4, (0.15, 0.9, 1.65), 6.5
DENSITY = 0.5  # points per square metre are multiplied by this (1.0 = denser, bigger file)
rng = np.random.default_rng(7)
P, C = [], []


def box(x0, x1, y0, y1, h0, h1, density, color):
    """Points on the visible faces of a box (top, sides; bottom only if it floats)."""
    faces = [("top", (x1 - x0) * (y1 - y0)), ("n", (x1 - x0) * (h1 - h0)), ("s", (x1 - x0) * (h1 - h0)),
             ("w", (y1 - y0) * (h1 - h0)), ("e", (y1 - y0) * (h1 - h0))]
    if h0 > 0.05:
        faces.append(("bottom", (x1 - x0) * (y1 - y0)))
    for face, area in faces:
        n = int(area * density * DENSITY + rng.random())
        if not n:
            continue
        u, v = rng.random(n), rng.random(n)
        if face in ("top", "bottom"):
            pts = np.c_[x0 + u * (x1 - x0), y0 + v * (y1 - y0), np.full(n, h1 if face == "top" else h0)]
        elif face in ("n", "s"):
            pts = np.c_[x0 + u * (x1 - x0), np.full(n, y0 if face == "n" else y1), h0 + v * (h1 - h0)]
        else:
            pts = np.c_[np.full(n, x0 if face == "w" else x1), y0 + u * (y1 - y0), h0 + v * (h1 - h0)]
        add(pts, color)


def add(pts, color):
    P.append(pts + rng.normal(0, 0.008, pts.shape))
    shade = 0.85 + rng.random((len(pts), 1)) * 0.3
    C.append(np.clip(np.array(color) * shade, 0, 1))


def build(grid):
    rows, cols = len(grid), len(grid[0])
    X = lambda c: c - (cols - 1) / 2   # east, metres (same centring as the viewers)
    Y = lambda r: (rows - 1) / 2 - r   # north, metres (Z-up frame: +y is north)
    x0, x1 = X(0) - 1.5, X(cols - 1) + 1.5
    y0, y1 = Y(rows - 1) - 1.5, Y(0) + 1.5
    n = int((x1 - x0) * (y1 - y0) * 8 * DENSITY)  # floor
    add(np.c_[x0 + rng.random(n) * (x1 - x0), y0 + rng.random(n) * (y1 - y0), np.zeros(n)], (.22, .22, .23))
    wall = (.62, .64, .66)
    for (a0, a1, fixed, along_x) in [(x0, x1, y0, True), (x0, x1, y1, True), (y0, y1, x0, False), (y0, y1, x1, False)]:
        n = int((a1 - a0) * ROOF * 10 * DENSITY)
        a, h = a0 + rng.random(n) * (a1 - a0), rng.random(n) * ROOF
        pts = np.c_[a, np.full(n, fixed), h] if along_x else np.c_[np.full(n, fixed), a, h]
        if not along_x:  # leave the dock doors open
            r = np.round((rows - 1) / 2 - a).astype(int)
            c = 0 if fixed == x0 else cols - 1
            door = np.array([0 <= k < rows and grid[k][c] == "D" for k in r]) & (h < 4)
            pts = pts[~door]
        add(pts, wall)
    for y in np.arange(y0 + 3, y1, 6):
        box(x0, x1, y - .15, y + .15, ROOF - .5, ROOF - .1, 3, (.5, .52, .55))
    for r, row in enumerate(grid):
        for c, ch in enumerate(row):
            x, y = X(c), Y(r)
            if ch in "#B":
                for dx, dy in ((-.45, -.45), (.45, -.45), (-.45, .45), (.45, .45)):
                    box(x + dx - .04, x + dx + .04, y + dy - .04, y + dy + .04, 0, RACK_H, 350, (.2, .42, .72))
                for h in LEVELS:
                    box(x - .48, x + .48, y - .48, y - .42, h - .06, h, 250, (.88, .48, .18))
                    box(x - .48, x + .48, y + .42, y + .48, h - .06, h, 250, (.88, .48, .18))
                    if rng.random() < .7:
                        box(x - .4, x + .4, y - .4, y + .4, h + .02, h + .52 + rng.random() * .15, 120, (.77, .6, .42))
            elif ch == "=":
                box(x - .5, x + .5, y - .6, y + .6, 0, 2.3, 120, (.36, .4, .45))
            elif ch in "XY":
                box(x - .5, x + .5, y - .45, y + .45, 0, .2, 160, (.36, .4, .45))
            elif ch == "C":
                box(x - .2, x + .2, y + .35, y + .5, 0, 1.2, 400, (.95, .75, .2))
            elif ch in "IWZE":  # a pallet waiting on a station, now and then
                if rng.random() < .4:
                    box(x - .4, x + .4, y - .4, y + .4, 0, .6 + rng.random() * .6, 120, (.77, .6, .42))


def write_ply(path, pts, cols):
    rgb = (cols * 255).astype(np.uint8)
    data = np.empty(len(pts), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("r", "u1"), ("g", "u1"), ("b", "u1")])
    data["x"], data["y"], data["z"] = pts[:, 0], pts[:, 1], pts[:, 2]
    data["r"], data["g"], data["b"] = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    head = ("ply\nformat binary_little_endian 1.0\ncomment made by make_ply.py from a layout (not a real scan)\n"
            f"element vertex {len(pts)}\nproperty float x\nproperty float y\nproperty float z\n"
            "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as f:
        f.write(head.encode())
        f.write(data.tobytes())


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else "layouts/site.json"
    out = sys.argv[2] if len(sys.argv) > 2 else "scans/" + os.path.splitext(os.path.basename(src))[0] + ".ply"
    grid = json.load(open(src))["map"]
    build(grid)
    pts, cols = np.vstack(P), np.vstack(C)
    write_ply(out, pts, cols)
    print(f"{out}: {len(pts):,} points, {os.path.getsize(out) / 1e6:.1f} MB, from {src} ({len(grid[0])} x {len(grid)} cells)")
