# Step 10: location numbers, inventory, live tasks and missing pallets

## Every place has a number

Every storage location, inbound dock, buffer spot, STP, drop and the palomat has a short number:

| Place | Numbers |
|---|---|
| Storage locations | S0001 … S1000 (location S0042 holds SKU-0042) |
| Inbound docks | IN1 … IN50 |
| Buffer spots | BUF1 … BUF300 |
| Pre-wrap / post-wrap STPs | PRE1 … PRE20, POST1 … POST10 |
| Empty-pallet drops, palomat | EMPTY1 …, PALOMAT |

On the dashboard's live map, tick **Location numbers** and set **Zoom** to 3× or 4×. Hover over any place to see what is on it: SKU, cases, pallet number, which robot is on its way, and any flag.

![Location numbers, task routes and a flagged buffer spot](step10-map-numbers.jpg)

## Inventory

The **Inventory** card lists every storage location and every pallet: on the docks, in the buffer, on STPs and on robots. Each row shows the location number, area, pallet number, SKU, cases and status. Status is full, part-picked, free, empty pallet, cases reserved for picks, or "AP-3 coming".

- Search by anything: `S0042`, `SKU-0042`, `BUF12`, `#812`, `coming`.
- Filter by area or state: free storage, empty pallets, flagged, and so on.
- Click a row to jump to it on the map.

## Live tasks: from → to

The **Live tasks** card shows every robot's current task by location number. For example, `AP-3  Put away  BUF23 → S0207`, or a pick `S0311 → a free pre-wrap STP` with its stops `PALOMAT › S0311 › S0199 › S0880 › …`. The current stop is in bold and finished stops are greyed out.

Tick **Destinations** to mark where each busy robot takes its pallet with a hollow square in its colour. Click a robot in the list to label its destination on the map. (No extra lines: the robot's own path line already shows the way.)

![Live tasks](step10-live-tasks.jpg)

## When the pallet isn't there

In a real warehouse a pallet is sometimes not where the system thinks it is. A forklift may have moved it, or the scan may have been wrong. When an AP bot arrives to lift a pallet, its sensor checks first. If nothing is there, the bot:

1. **flags the location** (red ring and "!" on the map, "⚠ no pallet found" in the inventory),
2. **ends the task**: it frees the destination it had reserved, and a hand-assigned task is marked *failed* with the reason,
3. **raises an alert** and writes a line in the activity log,
4. **takes its next task** straight away.

The flag clears itself when a pallet is put on that place again, or when you press **Clear flag** after checking the location.

**To try it:** in the Inventory card, press **Remove pallet** on a buffer spot, inbound dock or empty pallet that a robot is heading to (its status says "AP-n coming"). This works for any AP bot task that lifts a pallet: putaway from the inbound docks or the buffer, and empty-pallet extraction.

## In the code

- `Stop.pallet` is a check that runs when the robot arrives: is the pallet still there? `OpsSimulation.no_pallet()` handles a failed check.
- `OpsSimulation.robot_task()` gives a robot's task as from → to place names.
- `remove_pallet()` and `clear_flag()` are called by `/api/pallet/remove` and `/api/flag/clear`.
- `dashboard/inventory.js` holds the map numbers, hover card, task routes, Live tasks and Inventory.
