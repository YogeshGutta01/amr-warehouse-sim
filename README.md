# AMR Warehouse Simulator

A small, step-by-step Python simulator for autonomous mobile robots (AMRs) in a warehouse. It is built in stages, each adding one fleet-management idea.

![dashboard](lessons/step4-dashboard.jpg)

![3D view](lessons/step4-3d.jpg)

## Current stage: Step 5, two-way aisles

Aisles have a lane each way. Robots drive curves at corners, make U-turns, and swing into the other lane to pass a picker that is waiting for an operator. (Step 4 below is still how the work is organised.)

### Step 4, three kinds of robot

A distribution centre flow: **putaway** robots move pallets from inbound docks to storage, **picker** robots pick multi-order tasks across storage and drop pallets on pre-wrap staging points (STPs), and **wrap** robots feed the stretch-wrapper and move wrapped pallets to post-wrap STPs for the truck.

- Live fleet manager dashboard: pallet flow, robots by role, pick tasks (create, pin to a picker, urgent, cancel), robot commands
- 3D replay viewer with racks, docks, STPs, the wrapper and pallets
- Space-time ("cooperative") planning: robots book their routes in advance, so they avoid gridlock
- `compare.py` to compare layouts and planners by throughput

## Run it

Fleet manager dashboard, three-role warehouse (no installs needed):

```bash
python dashboard.py
```

The pygame window from Step 2:

```bash
pip install -r requirements.txt
python main.py
```

Click a light cell to add an order, **space** to pause, **up / down** to change speed.

### 3D view

Record a run of the three-role warehouse, then open the 3D viewer in your browser (it plays the recording, with 3D / Top / Front / Side / Follow cameras; drag to orbit, scroll to zoom):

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
| `layouts/two-way.json` | The Step 5 warehouse with one-way lanes (`v ^ > <`); the default for the dashboard and recorder |
| `layouts/three-roles.json` | The distribution centre: docks, storage, STPs, wrapper, robot parking, and all timings |
| `ops.py` | The three robot roles, jobs as lists of stops, the wrapper and trucks |
| `spacetime.py` | Space-time A* and the reservation table (cooperative planning) |
| `compare.py` | Runs layouts × planners on the same orders and prints a comparison |
| `alerts.py` | Alerts, bottlenecks and the traffic heatmap for the dashboard |
| `layout_tools.py` | Checks, saves and compares layouts for the layout editor (`dashboard/editor.html`) |
| `orders.py` | Customer orders: CSV import, priorities, due times, tracking each order to shipped |
| `assign.py` | Tasks a person assigns to a chosen robot, with a queue per robot |
| `make_layout.py` | Generates the big warehouse layout from a few numbers |
| `dashboard.py` | Web server: runs the fleet and serves the dashboard API |
| `dashboard/index.html` | The manager dashboard in the browser |
| `main.py` | Draws the simulation with pygame |
| `record.py` | Runs the fleet and saves every robot's position to `viewer/replay.js` |
| `viewer/index.html` | 3D replay viewer (three.js in the browser) |
| `viewer/scan.html` | 3D scan viewer: open a point cloud or mesh, align it with the layout, make a floor plan |
| `test_sim.py` | Runs the fleet headless and checks it behaves |
| `lessons/` | A beginner lesson and exercises for each step |

## Lessons

- [Step 1: warehouse layout and a single robot](lessons/step1.md) (code at tag `step-1`)
- [Step 2: the fleet manager](lessons/step2.md)
- [Step 3: the fleet manager dashboard](lessons/step3.md)
- [Step 4: three kinds of robot](lessons/step4.md)
- [Step 5: two-way aisles, curves and overtaking](lessons/step5.md)
- [Step 6: alerts, layout editor, order management](lessons/step6.md)
- [Step 7: assigning tasks by hand, the buffer in use](lessons/step7.md)
- [Step 8: the palomat (empty pallets for pickers)](lessons/step8.md)
- [Step 9: LM and action points (the robots' road map)](lessons/step9.md)
- [Step 10: location numbers, inventory, live tasks and missing pallets](lessons/step10.md)
- [Step 11: charging rule, shift manager and the fleet server](lessons/step11.md)
- [Step 12: a 3D scan of the warehouse](lessons/step12.md)

## Roadmap

- [x] Step 1: warehouse layout and a single robot
- [x] Step 2: many robots, orders, task allocation, traffic control, battery and charging
- [x] Step 3: fleet manager dashboard
- [x] Step 4: putaway, picker and wrap robots; space-time planning
- [x] Step 5: two-way aisles, curves, U-turns, overtaking
- [x] Step 6: alerts, layout editor, order management
- [x] Step 7: assign tasks to robots by hand
- [x] Step 8: palomat (empty pallets for pickers)
- [x] Step 9: LM and action points, robots routed on them
- [x] Step 10: location numbers, inventory list, live source → destination view, missing-pallet exceptions
- [x] Step 11: charging rule, shift manager, fleet server API
- [x] Step 12: show a 3D scan of a warehouse, line it up with the layout, make a floor plan from it
- [ ] Later: a four-way shuttle system
