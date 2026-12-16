# Step 9: LM and action points (the robots' road map)

Real AMR fleets don't drive on a grid. Their map is a graph drawn on top of the floor plan:

- **LM point (landmark)**: a point robots drive through, such as a junction, a corner or the start of a lane.
- **Action point (AP)**: a point where a robot does something, such as pick, put away, charge, park, load the wrapper or take an empty pallet. Every action point has an *action*.
- **Path**: a line from one point to the next that robots may drive along. It is **one-way** (an arrow) or **two-way**, and straight or **curved**.

A robot's route is a chain of paths from where it is to the action point of its next stop.

![Point map in the layout editor](step9-points-editor.jpg)

## Using it

1. Open the **Layout editor** and click **LM & AP points** (top left).
2. **Generate from grid** builds a point map that matches the lanes you painted: an action point in front of every storage location and on every station, and an LM point at every junction and turn. The big warehouse gets 1,766 LM points, 1,417 action points and 4,845 paths.
3. Edit it:
   - **Add landmark (LM)** and **Add action point (AP)** place points (pick the action first).
   - **Path, one-way** and **Path, two-way**: click a point, then the next one. Keep clicking to draw a chain. Clicking empty floor adds an LM point there. Press Esc to end the chain.
   - **Bend a path**: drag the middle of a path. Double-click it to make it straight again.
   - **Select / move**: click a point to rename it, give it a name like S0042, change its type or action, or drag it somewhere else. Click a path to make it one-way or two-way, reverse it or straighten it.
   - **Delete**: click a point or a path. Ctrl/⌘-Z undoes.
4. Tick **Robots drive only on these paths**. The check panel lists action points robots can't reach and points with no way out.
5. **Export…** saves the point map on its own; **Import…** loads one back.
6. Save. Then, on the dashboard, set **Overlay** to *LM & action points* to watch robots drive on it.

![Point map on the dashboard](step9-points-dashboard.png)

`layouts/big-points.json` is the big warehouse with a generated point map, and robots routed on it. In 30 minutes it does the same work as the grid version (61 tasks against 59).

## How it works

The point map is saved in the layout file:

```json
"points": [{"id": "LM1", "type": "LM", "cell": [3, 5]},
           {"id": "AP7", "type": "AP", "cell": [3, 6], "action": "pick", "name": "S0042"}],
"paths":  [{"from": "LM1", "to": "AP7", "two_way": false, "curve": [2.5, 7.5]}]
```

Each point sits on a grid cell, and a path covers the cells between its two points: along the row first, then the column. With `route_on_points`, `Warehouse.neighbors()` only offers the moves those paths allow, so the A* and space-time planners stay exactly the same. They simply see fewer roads.

## Robot names

The robots now have the names used on the floor:

| Robot | Name | Does |
|---|---|---|
| **AP bot** (Any Pallet) | AP-1 … AP-9 | putaway, buffer, empty-pallet extraction |
| **L bot** | L-1 … L-9 | picking |
| **H bot** | H-1, H-2 | wrapping |

"AP bot" is a robot and "action point" is a place on the map. The editor always writes action points out in full.
