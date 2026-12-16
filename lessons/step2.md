# Step 2: The fleet manager

![screenshot](step2.png)

In Step 1 one robot drove around on its own. Real warehouses run many robots, and the hard part is no longer "how do I get from A to B" but "who goes where, and how do they share the aisles". That job belongs to the **fleet manager**. This step builds a small one.

## Run it
```
pip install -r requirements.txt
python main.py
```
Four robots start at their parking spots (light blue `S` cells). Every 6 seconds a new order appears. An order means: drive to a rack, pick an item, and bring it to a pick station `P`.

What you see:
- a **grey box** is an order no robot has taken yet
- a **box in a robot's color** is the order that robot is driving to
- a **yellow square on a robot** means it is carrying an item
- the **bar above each robot** is its battery (red when low)
- the line from each robot is its planned path

Controls: click a light cell to add an order there, **space** pauses, **up / down** changes the speed (try x8 to see charging sooner).

To check everything without a window, run `python test_sim.py`. It runs 10 simulated minutes three times and checks that robots never touch, never get stuck for long and never run flat.

## The new files

**sim.py: the fleet manager.** No drawing here, just decisions. Each time step it does five things in order:

1. **Create orders.** `add_order` picks a random rack face (an aisle cell next to a rack) and a random `P`.
2. **Assign orders (task allocation).** `assign_orders` takes the oldest waiting order and gives it to the free robot with the shortest route to it. This is called a *greedy* rule: it makes the best choice for this one order right now, without planning ahead. It is simple and works well, but it is not always the best overall.
3. **Send low robots to charge.** An idle robot under 30% goes to the nearest free charger `C`.
4. **Move every robot**, using reservations (see traffic.py).
5. **Unblock** robots that have been waiting too long.

Each robot's job is a small **state machine**. A robot is always in exactly one state, and only certain events move it to the next:

```
idle -> to_pickup -> loading -> to_drop -> unloading -> idle
idle -> to_charger -> charging -> idle
```

Look at `update_task` in sim.py: it is just one `if` per state. State machines are how most robot software is organised, because they make it obvious what the robot is doing and what it is waiting for.

**traffic.py: no collisions, by construction.** The rule is: *a robot may only drive into a cell it has reserved, and a cell has one owner at a time.* A robot owns the cell it stands on, and while driving it also owns the next cell. So two robots can never be in the same cell, whatever else goes wrong. Real systems call this a reservation or "zone locking" scheme.

**robot.py: now asks before it moves.** `update` tries `traffic.reserve(next cell)`. If the cell is taken, the robot waits and counts how long. It also has a `battery` that drains a little per cell driven and a little per second.

## Deadlock: the problem reservations create

Reservations stop crashes, but they cause a new problem. Two robots nose to nose in a one-wide aisle each wait for the other's cell, forever. That is a **deadlock**.

`unblock` in sim.py fixes it in three steps:
1. After a short wait (`patience`), the robot plans a new route that treats other robots' cells as walls (`astar(..., avoid=...)`).
2. If that detour is much longer (more than `MAX_DETOUR` extra cells), it keeps waiting, since the other robot usually moves in a moment.
3. If it has been stuck for `GIVE_UP_WAITING` seconds, it takes any detour.

The patience is random (0.5 to 2 s). Without that, two stuck robots would re-plan at the exact same moment, both back off, both come back and block each other again. A little randomness breaks the tie. (Ethernet uses the same trick when two computers talk at once.)

## Battery: plan the whole trip

The first version of this step let any robot above 30% take a job, and robots ran flat in the middle of an aisle. Now `assign_orders` checks that the robot can drive **to the pickup, to the drop-off, and then to a charger**, and still have 15% left. Fleet managers really do this check, because a dead robot blocks an aisle for everyone.

## Things to try
1. In sim.py, change `order_interval` (in `Simulation.__init__`) from 6 to 3. Orders arrive faster than four robots can handle. Watch "waiting" grow and the average time climb. How many robots would you need? Add `S` cells to `warehouse.json` to find out.
2. Set `GIVE_UP_WAITING` to a huge number and run `python test_sim.py`. One of the runs deadlocks and the test catches it.
3. Change the allocation rule to give each order to the robot with the **most** battery instead of the nearest. Compare orders per minute.
4. Turn off charging by setting `LOW_BATTERY = 0` and `RESERVE = 0`. What happens?

## Next: Step 3
Smarter planning: robots that plan in space *and* time (so they plan around each other instead of reacting), and comparing warehouse layouts by throughput.
