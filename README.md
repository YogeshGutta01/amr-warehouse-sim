# AMR Warehouse Simulator

A small, step-by-step Python simulator for autonomous mobile robots (AMRs) in a warehouse. It is built in stages, each adding one fleet-management idea.

![screenshot](lessons/step2.png)

## Current stage: Step 2, the fleet manager

- Four robots and a steady stream of pick orders
- Task allocation: each order goes to the nearest free robot that has enough battery for the whole trip
- Traffic control with cell reservations, so robots can never collide
- Deadlock breaking: blocked robots re-plan around each other
- Batteries that drain while driving, and chargers robots visit when low
- Live stats: orders done, orders per minute, average order time

## Run it

```bash
pip install -r requirements.txt
python main.py
```

Click a light cell to add an order, **space** to pause, **up / down** to change speed.

### 3D view

Record a run, then open the 3D viewer in your browser (it plays the recording, with 3D / Top / Front / Side / Follow cameras; drag to orbit, scroll to zoom):

```bash
python record.py
open viewer/index.html
```

Check the fleet without a window (no collisions, no deadlocks, no flat batteries):

```bash
python test_sim.py
```

## Files

| File | What it does |
| --- | --- |
| `warehouse.json` | The layout as data (`.` aisle, `#` rack, `P` pick station, `C` charger, `S` robot home) |
| `layout.py` | Loads the grid and answers "is this cell free?" and "where can I move?" |
| `pathfinding.py` | A* search with a Manhattan-distance heuristic, optionally avoiding cells |
| `robot.py` | A robot that reserves cells before driving into them, with a battery |
| `traffic.py` | Cell reservations: one robot per cell |
| `sim.py` | The fleet manager: orders, allocation, charging, deadlock breaking |
| `main.py` | Draws the simulation with pygame |
| `record.py` | Runs the fleet and saves every robot's position to `viewer/replay.js` |
| `viewer/index.html` | 3D replay viewer (three.js in the browser) |
| `test_sim.py` | Runs the fleet headless and checks it behaves |
| `lessons/` | A beginner lesson and exercises for each step |

## Lessons

- [Step 1: warehouse layout and a single robot](lessons/step1.md) (code at tag `step-1`)
- [Step 2: the fleet manager](lessons/step2.md)

## Roadmap

- [x] Step 1: warehouse layout and a single robot
- [x] Step 2: many robots, orders, task allocation, traffic control, battery and charging
- [ ] Step 3: space-time planning and comparing layouts by throughput
