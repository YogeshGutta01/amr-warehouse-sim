# Step 4: Three kinds of robot (putaway, picking, wrapping)

![dashboard](step4-dashboard.jpg)
![3D view](step4-3d.jpg)

Until now every robot did the same job: carry one item from A to B. A real distribution centre runs a **chain** of jobs, and different robots do different parts of it:

```
 truck ──► INBOUND DOCK ──putaway──► STORAGE ──picker──► PRE-WRAP STP ──wrap bot──► WRAPPER ──wrap bot──► POST-WRAP STP ──► truck
```

| Robot | Parks on | Its job |
| --- | --- | --- |
| **Putaway** (blue) | `u` | Take a full pallet from an inbound dock `I` to an empty storage location. If storage is full, park it in the **buffer** `B`, then move it on to storage as soon as a location frees up. |
| **Picker** (green) | `k` | Get a **pick task** (several customer orders), drive to every storage location on it, then drop the finished pallet on a free **pre-wrap STP** `W`. |
| **Wrap** (orange) | `r` | Take a pallet from a pre-wrap STP to the wrapper **infeed** `X`. When the wrapper has finished, take it from the **outfeed** `Y` to a free **post-wrap STP** `Z`. |

STP means staging point: a marked spot on the floor where a pallet waits for the next robot.

## Run it
```
python dashboard.py        (the live fleet manager dashboard)
python record.py           (record 5 minutes, then:)
open viewer/index.html     (watch it in 3D)
python test_sim.py         (check everything)
```

## The layout: `layouts/three-roles.json`
Each character is one 1 m cell. New ones in this step: `I` inbound dock, `B` buffer, `W` pre-wrap STP, `X` wrapper infeed, `=` wrapper machine, `Y` wrapper outfeed, `Z` post-wrap STP, and `u` `k` `r` robot parking spots. **One robot per parking spot**: to add a picker, add a `k`.

The `"operations"` section holds every number you might want to change:

| Setting | Meaning |
| --- | --- |
| `inbound_pallet_every_s` | how often a truck delivers a pallet |
| `pick_task_every_s` | how often a new pick task appears |
| `orders_per_task`, `stops_per_task` | size of a pick task (min, max) |
| `pick_seconds`, `handle_seconds` | time to pick at a location, and to lift or set down a pallet |
| `wrap_seconds` | time the wrapper needs per pallet |
| `ship_after_s` | how long a wrapped pallet waits before the truck takes it |

New rule: robots may drive **into** a station or a parking spot when it is their goal, but never **through** one, because a pallet or a parked robot may be standing there (`NO_THROUGH` in layout.py).

## How it works: `ops.py`

**A job is a list of stops.** Every job, for every role, has the same shape:

```python
Job("putaway", [
    Stop(dock, "to inbound dock", "lifting pallet", 2, take),   # drive, work 2 s, then take()
    Stop(loc,  "to storage",      "storing pallet", 2, store),  # drive, work 2 s, then store()
])
```

At each stop the robot drives there, works for a few seconds, and then the stop's function changes the warehouse (a pallet leaves the dock, stock goes up). `update_task` runs any job like this, so a putaway, a 6-stop pick and a wrapper run all use the same 20 lines of code. A picker's job just has more stops:

```
to pick 1/5 → picking 1/5 → to pick 2/5 → ... → to pre-wrap STP → dropping pallet
```

**Choosing who does what** happens in three functions, one per role:
- `assign_putaway`: first, move pallets waiting in the **buffer** into any storage location that has just become empty (oldest pallet first). Then, for each pallet at a dock, find the **nearest empty storage location**; if storage is full, take it to a free buffer spot instead. That frees the dock for the next truck. Only when storage **and** the buffer are full do pallets stay on the docks.
- `assign_picking`: the next pick task needs a **free pre-wrap STP first**. If they are all full, pickers wait. This is called **back-pressure**: if the wrapper falls behind, picking slows down instead of filling the floor with pallets. The picker visits locations in **nearest-next** order, a simple answer to the "travelling salesman" problem.
- `assign_wrapping`: **clearing the outfeed comes first**. A wrapped pallet sitting on the outfeed stops the wrapper, which stops the whole outbound side.

**Claiming.** When a robot is sent to a dock, a storage location or an STP, that cell goes into `self.claimed`. No second robot is sent to the same pallet or the same empty spot. Stock works the same way: when a pick task is created, its cases are **reserved**, so two tasks never count on the same cases.

**Opportunity charging.** A robot with no work and less than 50% battery goes to top up. Busy warehouses do this so robots rarely need a long charge in the middle of a rush.

## Smarter planning: `spacetime.py`

In Step 2 each robot planned as if it were alone, then waited when it bumped into someone. Now robots plan in **space and time**. Time is cut into ticks (one tick = time to drive one cell). A plan says where the robot will be at every tick, and those (cell, tick) pairs are booked in a shared **reservation table**. The next robot to plan treats booked pairs as walls *at that moment only*, so it can follow behind another robot or wait one tick to let it pass. "Wait here one tick" is a legal move in the search, written as the same cell twice in the path.

Try `python compare.py`: it runs the older layouts with both planners on the same orders. With 8 robots, the old planner gets into **gridlock** (every robot waiting for another, forever) and drops to 2 to 4 tasks a minute. The new planner keeps them moving at 17 to 23.

The cell reservations from Step 2 are still there underneath as a safety net: if a robot falls behind its timetable, it still can't drive into an occupied cell.

## Things to try
0. Run with storage starting full to watch the buffer work: in `layouts/three-roles.json` set `"initial_fill": 1.0` and `"inbound_pallet_every_s": 20`. The buffer fills first, then empties pallet by pallet as pickers empty storage locations.
1. Set `wrap_seconds` to 60. Watch the pre-wrap STPs fill up, and then pickers wait (back-pressure). How many wrap robots or wrappers would you need?
2. Remove one `k` from the layout. How many orders per hour do you lose?
3. In the dashboard, pause both wrap robots. What fills up first?
4. Change `assign_putaway` to choose the empty location **closest to the pickers' busiest area** instead of closest to the dock. (Real warehouses keep fast-selling products near outbound. This is called slotting.)

## Next: Step 5
Two-way aisles, curves and overtaking. From Step 5 on, `dashboard.py` runs `layouts/two-way.json`; to run this layout again, use `python dashboard.py layouts/three-roles.json`.
