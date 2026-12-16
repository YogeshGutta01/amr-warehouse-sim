# Step 5: Two-way aisles, curves, U-turns and overtaking

![lanes on the dashboard map](step5-lanes.png)
![3D view](step5-3d.jpg)

Real AMRs don't drive in squares. They follow **lanes** painted (or programmed) on the floor, round their corners, and when a robot ahead is stopped, they **swing out and pass** it.

## Run it
```
python dashboard.py        (now runs layouts/two-way.json)
python record.py
open viewer/index.html
python test_sim.py
```

## The map: one-way lanes
Every aisle is now two cells wide, one lane each way, and robots keep right:

| Char | Meaning |
| --- | --- |
| `v` `^` | lane going south / north (the aisles between racks) |
| `>` `<` | lane going east / west (the cross aisles) |
| `+` | junction: any direction |
| `.` | open floor, any direction |

The lanes are drawn as faint arrows on the dashboard map and painted on the 3D floor.

## Lanes are a *cost*, not a wall: `layout.py` `move_cost()`
If lanes were walls, a robot stuck behind a stopped robot could never get past. So each step has a cost:

| Step | Cost |
| --- | --- |
| along the lane | 1 |
| sideways into the other lane | + 0.5 |
| against the lane (wrong way) | + 1 for each lane cell it touches |

A* (and the space-time planner) now add up costs instead of counting steps. Normally driving with the lanes is cheapest, so robots keep right. But **waiting** also costs 1 per tick. So when a picker has stopped for 10 seconds while **waiting for the operator**, waiting behind it would cost about 20, and swinging into the other lane for two cells costs about 5. The planner picks the overtake by itself. Nobody wrote an "overtake" rule:

```
PICK-2 drove (0,6) (1,6) (2,6) (2,7) (3,7) (4,7) (4,6)
                         └─ out ─┘ past PICK-1 └ back in
```

That's the `test_overtake` test. The other lane is still checked in the reservation table, so a robot only borrows it when nobody is coming the other way.

Why does the planner know the picker will stand still? When a robot is sent to a stop, it books that cell for its whole working time (`hold` in `ops.py`), so other robots plan around it in advance.

A **U-turn** is the same trick: to go back the way it came, a robot steps sideways into the opposite lane at a junction or along the aisle, which is cheaper than going round the block.

## Curves: `robot.py` `pose`
Underneath, robots still move cell to cell, because cell reservations are what keep them from colliding. Only the **drawing** is rounded. When a path turns, the robot is drawn on a curve that starts half a cell before the corner and ends half a cell after it. It's a **quadratic Bézier curve**: start point, end point, and the corner as the "pull" point:

```python
point(u) = (1-u)² · start  +  2u(1-u) · corner  +  u² · end      u from 0 to 1
```

A lane change is two quick curves, an S-bend, and a U-turn is two curves back to back. The dashboard and the 3D viewer both use `pose`.

## Things to try
1. Set `WRONG_WAY_COST` in `layout.py` to 10. Robots now prefer to wait behind a stopped picker. Watch `avg pick task time` go up.
2. Set `pick_seconds` to 3 in `layouts/two-way.json`. Do robots still overtake? (Waiting 6 ticks is cheaper than the swing-out.)
3. Make the cross aisles one cell wide with `.`. What happens to the traffic?

## Next
A layout editor, or a four-way shuttle system with lifts.
