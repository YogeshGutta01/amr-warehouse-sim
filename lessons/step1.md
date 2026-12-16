# Step 1: Warehouse layout and a single robot

> The code for this step is saved at the git tag `step-1`. To see it: `git checkout step-1` (and `git checkout main` to come back). The main branch now has Step 2.

![screenshot](step1.png)

## Run it
```
pip install pygame
python main.py
```
The robot tours the pick stations (P) and chargers (C). Click any light cell to send it there. The blue line is its planned path.

## What each file teaches

**warehouse.json: the layout as data.** Every character is a 1 m cell: `.` aisle, `#` rack, `P` pick station, `C` charger, `S` robot start. Keeping the layout as data (not code) is what later lets us edit layouts and compare them, which is the core idea behind layout simulation tools.

**layout.py: the grid model.** Loads the map into a 2D list and answers two questions the rest of the system needs: "is this cell free?" and "where can I move from here?" (`neighbors`, 4 directions).

**pathfinding.py: A\*.** A* explores cells in order of `f = g + h`, where `g` is steps taken so far and `h` is a guess of steps left (Manhattan distance). Because the guess never overestimates, the first route that reaches the goal is a shortest one. A heap keeps the lowest-`f` cell on top.

**robot.py: motion.** Planning is on a grid, but motion is continuous: each frame the robot moves `speed × dt` toward its next waypoint. Separating "plan a path" from "follow it over time" is how real fleet managers work too.

**main.py: the sim loop.** Every frame: read input, give idle robots a new goal, advance time (`update(dt)`), draw. Every simulator, 2D or 3D, is this loop.

## Try these exercises
1. Edit `warehouse.json`: add a rack row or a new `P`, and watch the paths change.
2. In `layout.py`, add diagonal moves to `neighbors`. What breaks in the heuristic? (Hint: Manhattan can now overestimate.)
3. Make the robot pause 2 seconds at each pick station before moving on.

## Next: Step 2
Several robots, a stream of orders, task allocation, and collision avoidance.
