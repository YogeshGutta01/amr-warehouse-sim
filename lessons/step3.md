# Step 3: The fleet manager dashboard

![dashboard](step3-dashboard.jpg)

In Step 2 the fleet manager made every decision by itself. Real warehouses also have a **person** in charge: a shift manager who watches the robots, creates urgent jobs, sends one robot to a particular task, or stops a robot that is acting up. They do that from a **dashboard**. In this step you build one.

## Run it
```
python dashboard.py
```
Your browser opens `http://localhost:8000`. Press **Ctrl+C** in Terminal to stop it. (This step needs nothing extra installed: it only uses Python's standard library.)

## What you can do
- **Create a task**: click a cell next to a rack on the map (or leave it random), choose a drop-off station, choose a robot or "Auto-assign", and press **Create task**.
- **Assign to a specific robot**: press **Assign task** on a robot's card, or pick it in the Robot list. The task is **pinned** (📌): it waits for that robot, even if others are free.
- **Urgent**: tick it and the task jumps to the front of the queue.
- **Cancel** a task that no robot has started yet.
- **Robot commands**: **Pause** (the robot stops where it is), **Resume**, **Charge**, **Go home**.
- **Automatic orders**: turn off to make every task by hand.
- **Watch**: the numbers at the top (tasks per minute, average task time), every robot's state and battery, the task table, and the activity log.

Try this: pause AMR-2, then create a task pinned to AMR-2. The other robots are idle, but nobody takes it. Resume AMR-2 and it drives off to do it.

## How it works: three pieces

```
 browser  (dashboard/index.html)      dashboard.py (web server)        sim.py (fleet manager)
 ------------------------------       -------------------------        ----------------------
 every 0.2 s: GET /api/state   --->   reads the simulation      --->   robots, orders, stats
 Create task:  POST /api/orders --->  checks the request        --->   sim.add_order(...)
 Charge:       POST /api/command -->  finds the robot           --->   sim.command(robot, "charge")
```

**1. sim.py, the brain (same as Step 2, plus a few additions).**
- `add_order(pickup, drop, robot, urgent)` can now take a robot name. That robot name is stored as `order.requested`.
- `assign_orders` now looks at **every** waiting order, not just the first. A pinned order only matches its own robot. If it can't be assigned yet, the manager moves on to the next order instead of stopping, so one pinned task never blocks everyone else.
- `command(robot, action)` handles pause, resume, charge and home. A paused robot keeps its cell reserved (so nobody drives into it) but does nothing.
- `cancel_order(id)` removes a task that hasn't started.

**2. dashboard.py, the web server.** It runs the simulation in a background **thread** in real time and answers requests from the browser. The answers are **JSON**, a text format both Python and JavaScript can read:

```json
{"name": "AMR-2", "state": "to_pickup", "battery": 75.3, "order": 8, "paused": false}
```

This list of addresses (`/api/state`, `/api/orders`, `/api/command`...) is called an **API**. Real fleet managers work the same way: the robots, the dashboard and the warehouse software all talk to the fleet manager through an API.

Notice the **lock** (`with self.lock:`). The simulation thread and the web server run at the same time. Without the lock, the browser could read a robot halfway through a step, or a new task could be added in the middle of `assign_orders`. The lock means only one of them touches the simulation at a time.

The server also **checks every request** before acting on it: a pickup must be next to a rack, a drop-off must be a `P`, and the robot must exist. Never trust what a client sends.

**3. dashboard/index.html, the screen.** Plain HTML, CSS and JavaScript, no framework. Every 200 ms it asks for `/api/state` and redraws. This is called **polling**. It's simple and fine for a handful of robots; big systems push updates instead (with WebSockets), so the browser doesn't have to keep asking.

## Things to try
1. Turn off automatic orders and create 6 tasks pinned to AMR-1 only. How long does the last one wait compared with auto-assign? This is why pinning is used rarely in real warehouses.
2. Add a **"Return all to base"** button: a new action in `Simulation.command`, a new button in the HTML, and a new route in `dashboard.py`.
3. Show each robot's **utilisation** on its card: the percentage of time it was not idle. (Hint: add a counter in `update_task`.)
4. Make a robot's card turn red when its battery is below 20%.

## Next: Step 4
Three kinds of robot (putaway, picking, wrapping) and smarter planning. Note: from Step 4 on, `python dashboard.py` runs the three-role warehouse. The Step 3 version is saved at the git tag `step-3`.
