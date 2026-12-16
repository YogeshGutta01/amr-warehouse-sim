# Step 8: the palomat (empty pallets for pickers)

![palomat in the pallet flow](step8-palomat.jpg)

Until now a picker magically had an empty pallet on board when it started a pick task. Real pickers have to collect one. A **palomat** is a machine that holds a stack of empty pallets and hands them out one at a time.

## The empty-pallet loop

1. **Picker → palomat.** Every pick task now starts at the palomat (`M` on the map): the picker drives there, takes an empty pallet (`taking an empty pallet`), and only then visits its storage locations.
   - Only one robot can be at the palomat at a time (the cell is *claimed*). Others wait where they are.
   - A pick task only starts if the palomat has an empty pallet for that picker. If it is empty, a critical alert says so.
2. **Storage pallet emptied.** When a pick takes the last case from a storage location, the wooden pallet is still standing there. The location can't take a new pallet until it is cleared (`empty_locations()` skips it).
3. **Putaway robot → empty-pallet drop.** A putaway robot fetches the empty pallet and stacks it on an **empty-pallet drop** location (`E`), up to 15 per stack. At most 3 putaway robots do this at once, so inbound pallets still get put away.
4. **Drop → palomat.** Every 20 seconds, if the palomat has room, a stack from the fullest drop is loaded into it (an operator with a pallet jack, or a conveyor). The palomat holds 30.
5. **New empties.** Picks empty storage pallets more slowly than pickers use pallets, so each inbound truck also brings 5 new empty pallets for the drops.

## Where to see it

- **Pallet flow** has a **Palomat** stage: pallets in the palomat, pallets stacked on the drops, and empty pallets still waiting in storage.
- **Live map:** the palomat (`PAL`) and drops (`EMP`) show a grey stack that grows with the number of pallets. Storage locations holding an empty pallet get a grey outline.
- **3D view:** wooden stacks on the PALOMAT and EMPTY PALLETS pads grow and shrink. A robot carrying an empty pallet shows just the wooden base.
- **Layout editor:** two new tools, *Palomat* and *Empty-pallet drop*. The check makes sure robots can reach them.

## Settings (`operations` in the layout file)

| Setting | Default | Meaning |
|---|---|---|
| `palomat_capacity` | 30 | empty pallets the palomat holds |
| `palomat_start` | 20 | empty pallets in it at the start |
| `empty_stack` | 15 | empty pallets per drop location |
| `palomat_load_s` | 20 | seconds to load one stack into the palomat |
| `max_empty_jobs` | 3 | putaway robots fetching empty pallets at once |
| `empties_per_truck` | 5 | new empty pallets each truck brings |

Layouts without an `M` work exactly as before.

## Seeing empty pallets in storage, and their extraction tasks

![empty pallets card](step8-empties.jpg)

The **Empty pallets in storage** card lists every storage location that holds an empty pallet:
- how long it has been empty;
- its **extraction task**: waiting for a free putaway robot, assigned by hand, a robot on its way, or the robot carrying it to a drop;
- which putaway robot has it;
- **📍** to flash the location on the map, and **Extract now** to give the extraction to a robot you choose. It goes to the front of that robot's queue.

**Recently extracted** shows the last ones: where each went, which robot took it, and how long the location stood blocked.

On the live map an empty pallet in storage is a bare wooden pallet with a frame. The frame is **amber** while it waits and **teal** while a robot is extracting it. In 3D it has an amber marker above it.

Each extraction remembers its location, drop, robot and times (`sim.extractions`, `sim.extracted`). A hand-assigned one is a `ManualTask` of kind `extract` (`assign.py`), so it uses the same queue as the other hand-assigned tasks.

The single wrapper was also generalised into a list of `Wrapper`s. Each infeed `X` is paired with the nearest outfeed `Y` on its right, and wrap robots feed whichever wrapper is least busy. That is the first step towards more throughput.
