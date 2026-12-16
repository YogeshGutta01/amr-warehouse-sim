# Step 7: assigning tasks to robots by hand, and a busy buffer

![assign a task](step7-assign.jpg)

## Assigning tasks: `assign.py` and the "Assign a task" card

Until now the fleet manager decided everything itself, except that a pick task could name its picker. Now a person can give **any** robot a job.

| Tab | What you can assign |
|---|---|
| **Pick** | Create a pick task for a chosen picker, or give a waiting pick task to a picker. In the **Customer orders** table, *Assign to…* picks one order straight away, on its own pallet, with the picker you choose. |
| **Putaway** | Move one pallet from an inbound location or buffer spot to an empty storage location or a free buffer spot. "Auto" means the nearest empty storage location. |
| **Wrap** | Take a pallet from a chosen pre-wrap STP to the wrapper, or unload the wrapper outfeed onto a post-wrap STP. |

- **📍** lets you click the place on the live map instead of choosing from a list.
- Every place has a short name: `IN3`, `BUF12`, `PRE5`, `POST2`, and `S0042` for the storage location holding `SKU-0042`.
- **Give task** on any robot card opens the right tab with that robot already chosen.

**The queues.** A hand-assigned task waits until its robot is free.
- Tasks given to the same robot form **its queue**. The robot card shows it, and *Assigned tasks* lets you move a task earlier (↑) or later (↓), or remove it (✕).
- "Any free robot" tasks go to the first free robot of the right type.
- Hand-assigned tasks always start before automatic ones. A robot with tasks in its queue gets no automatic work, so it is free for yours.
- **Do this before its other tasks** puts the new task at the front.

**Claims.** As soon as you assign a task, its pallet and destination are *claimed*. That way the automatic dispatcher never sends a second robot for the same pallet, and never fills your chosen spot first.

The server says why a task is refused, for example "buffer spot BUF4 isn't free", "PUT-1 is not a wrap robot", or "the pallet on IN26 is already being moved".

## Seeing the buffer in use

![buffer in 3D](step7-buffer-3d.jpg)

- `big.json` now starts with storage **90% full** and **40% of the buffer** (120 spots) holding pallets (`initial_fill`, `initial_buffer_fill`).
- Full buffer spots are drawn on the live map with a bigger pallet and a blue frame. In 3D they appear as pallets on the blue BUFFER pads.
- Putaway robots move buffer pallets to storage, oldest first, whenever a storage location is empty. With trucks arriving every 4 minutes, storage fills again and new pallets go to the buffer, so you can watch it fill and empty.
- **Fill** in the Pallet flow card puts a pallet on every free buffer spot.
- The Buffer counter shows how many spots are full. The alert now says whether robots are emptying the buffer into storage or storage really has no room.
