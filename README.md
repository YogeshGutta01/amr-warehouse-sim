# AMR Warehouse Simulator

A small, step-by-step Python simulator for autonomous mobile robots (AMRs) in a warehouse. It is built in stages, each adding one fleet-management idea.

![screenshot](screenshot.png)

## Current stage: Step 1, one robot and A* path planning

- A grid warehouse loaded from `warehouse.json` (aisles, racks, pick stations, chargers)
- A* shortest-path planning on the grid
- Smooth, time-stepped robot motion along the planned path
- A pygame window: the robot tours stations, and you can click any free cell to send it there

## Run it

```bash
pip install -r requirements.txt
python main.py
```

## Files

| File | What it does |
| --- | --- |
| `warehouse.json` | The layout as data (`.` aisle, `#` rack, `P` pick, `C` charger, `S` start) |
| `layout.py` | Loads the grid and answers "is this cell free?" and "where can I move?" |
| `pathfinding.py` | A* search with a Manhattan-distance heuristic |
| `robot.py` | A robot that follows its path at a set speed |
| `main.py` | The simulation loop and drawing |
| `LESSON.md` | Notes and exercises for this step |

## Roadmap

- [x] Step 1: warehouse layout and a single robot
- [ ] Step 2: multiple robots, an order stream, task allocation and collision avoidance
