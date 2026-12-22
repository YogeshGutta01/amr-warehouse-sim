# Step 12: a 3D scan of the warehouse

Robots in the simulator drive on a grid we drew by hand. A real building never matches the drawing
exactly: a rack row is half a metre off, a column sits in an aisle, a machine was moved. A 3D scan
(a laser scanner or a phone with LiDAR) measures what is really there. This step lets you open a
scan, line it up with the simulator's layout, and turn it into a floor plan draft.

![A sample scan lined up with the large layout](step12-scan.jpg)

## Try it

```bash
python3 record.py
```
```bash
open viewer/scan.html
```

Press **Sample scan** to see a made-up scan of the current layout, or **Open scan file…** (or drag a
file onto the page) to open your own.

| What you can open | Formats |
|---|---|
| Point clouds | `.ply` (text or binary), `.pcd`, `.xyz` / `.txt` / `.csv` / `.pts` (x y z, optional r g b) |
| Meshes | `.obj`, `.glb` / `.gltf` |

Most scanner apps can export one of these. Use metres. Very big scans are thinned to 6 million points
so the browser stays smooth.

## Lining it up

A scan comes in the scanner's own frame: turned, shifted, and usually with Z pointing up.

- **Auto-align** finds the turn that makes the scan's footprint smallest (that is when the walls and
  rack rows run along the grid), puts the floor at height 0, and centres the scan on the layout.
- **Turn 90°** if it ends up sideways or upside down. The floor plan check below tells you which way is right.
- **Turn / Move east / Move south / Floor height / Scale** fine-tune it by hand.
  Tick **Also scale it to the layout size** if the simulator's cells are not real metres.
- **Save alignment** remembers it in the browser for that file and downloads it as JSON.
- **Hide above** cuts off the roof so you can look down into the aisles. **Colour by height** helps
  when the scan has no colours.

## Floor plan from the scan

**Make floor plan** cuts the aligned scan into 1 m cells. A cell with enough points between knee and
head height (0.35 to 2 m) is blocked (`#`, a rack or a wall); the rest is open floor (`.`).

The preview compares it with the layout: orange cells are racks in both, grey cells are blocked only
in the scan (walls, machines, something in the aisle), dark red cells are racks in the layout that the
scan found empty. "Agree on 828 of 828 rack cells" means the layout matches the building.

**Download as layout** saves it as a layout JSON. Put it in `layouts/`, open it in the Layout editor,
and add the docks, stations, lanes and parking, then the LM and action points (Step 9).
