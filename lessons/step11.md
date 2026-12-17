# Step 11: charging rule, shift manager and the fleet server

## Charging rule

A robot whose battery is below **20%** finishes the task it is on, then drives straight to a charger instead of taking new work. It never drops a task halfway. Change the 20% with **🔋 Charge below** in the dashboard header. Below that level a robot isn't offered new work, so it can't start a task it may not finish.

## Shift manager

The simulation clock is now a time of day (Day 1 starts at 06:00), shown in the header. The **Shift manager** card holds:

- **The shift plan.** Morning 06:00–14:00, Afternoon 14:00–22:00 and Night 22:00–06:00, each with a 30-minute break. Change the times or add shifts, then press **Save shift plan**. Overlapping shifts and breaks outside their shift are refused.
- **All robots work every shift.** The AP, L and H bots are all on duty in every shift.
- **Breaks are the charging window.** No new work starts during a break. Each robot finishes its task, then charges up to 90% if it's below that. Trucks still arrive. **Call a 15 min break now** starts an extra break whenever you need one.
- **Handover note.** Type what the next shift needs to know. It is saved with the shift's report.
- **KPIs per shift.** Pallets received and put away, pick tasks, orders, wrapped, shipped, how busy each robot type was, charges and missing pallets. The table shows the live shift first, then the last eight shifts. **Download CSV** gives all of them.

In an 8-hour Morning shift on the big warehouse: 715 put away, 673 pick tasks (84 an hour), 1,765 orders and 654 pallets shipped. The H bots were the busiest at 78%.

## The fleet server

A real site has one central fleet server. The warehouse system (WMS), the dashboard and the robots all talk to it, and never to each other:

```
WMS / scripts ──orders, tasks──►  FLEET SERVER  ──missions──►  robots
dashboard     ◄──state, events──  /fleet/v1     ◄──position, battery, done──
```

Start it with:

```bash
python3 fleet_server.py
```

That runs the robots, the dashboard and the API at `http://localhost:8000/fleet/v1`. `HOST=0.0.0.0` opens it to other devices on your network. `FLEET_API_KEY=…` makes every call send the header `X-API-Key`.

| Call | What it does |
|---|---|
| `GET /fleet/v1/status` | clock, shift, break, counts |
| `GET /fleet/v1/robots`, `/robots/AP-3` | position (cell, place and LM/action point), battery, state, task |
| `GET /fleet/v1/robots/AP-3/mission` | the mission sent to the robot: move → lift → move → drop … |
| `POST /fleet/v1/robots/AP-3/commands` | `{"action": "pause" \| "resume" \| "charge" \| "home"}` |
| `GET / POST /fleet/v1/tasks` | pick tasks (`P12`) and hand-assigned tasks (`M5`); post `{"type": "putaway", "source": "BUF12", "dest": "S0042", "robot": "AP-2"}` or `{"type": "pick", "orders": 3}` |
| `GET / DELETE /fleet/v1/tasks/M5` | one task / cancel it if it hasn't started |
| `GET / POST /fleet/v1/orders` | customer orders; post `{"items": "SKU-0042 x2, SKU-0107"}` |
| `GET /fleet/v1/locations?q=S004` | every location: number, area, SKU, cases, pallet, flag |
| `GET /fleet/v1/events?since=0` | events after an id: `mission_sent`, `mission_done`, `task_done`, `no_pallet`, `battery_low`, `shift_change` |
| `GET /fleet/v1/events/stream` | the same events live (Server-Sent Events) |

`fleet_client.py` shows how a WMS would use it:

```bash
python3 fleet_client.py robots
python3 fleet_client.py putaway BUF12 S0042 AP-2
python3 fleet_client.py mission AP-2
python3 fleet_client.py watch
```

A mission looks like this:

```
AP-2 mission AP-2:80560: putaway BUF27 -> S0223
   1. move       BUF27        active
   2. lift       BUF27        pending
   3. move       S0223        pending
   4. drop       S0223        pending
```

The robots are still simulated inside the server, but they are driven only by missions. Moving a robot out of the simulator later means sending it these missions over the network instead.
