"""Run the fleet for 10 simulated minutes with no window and check it behaves.

Run:  python test_sim.py
"""
import math

from layout import Warehouse
from sim import Simulation


def run(minutes=10, dt=0.05, seed=1):
    sim = Simulation(Warehouse("warehouse.json"), seed=seed)
    min_gap = float("inf")
    longest_wait = 0.0
    lowest_battery = 100.0
    while sim.time < minutes * 60:
        sim.step(dt)
        robots = sim.robots
        for i, a in enumerate(robots):
            longest_wait = max(longest_wait, a.stuck)
            lowest_battery = min(lowest_battery, a.battery)
            for b in robots[i + 1:]:
                min_gap = min(min_gap, math.hypot(a.x - b.x, a.y - b.y))
    return sim, min_gap, longest_wait, lowest_battery


def test_manager_controls():
    """Step 3: a task pinned to a paused robot waits, even when others are free."""
    sim = Simulation(Warehouse("warehouse.json"), order_interval=None)
    amr2 = sim.robots[1]
    sim.command(amr2, "pause")
    order = sim.add_order(robot="AMR-2")
    for _ in range(100):
        sim.step(0.05)
    assert order.robot is None, "pinned task went to the wrong robot"
    sim.command(amr2, "resume")
    while order.done is None and sim.time < 120:
        sim.step(0.05)
    assert order.robot == "AMR-2" and order.done, "pinned task was not delivered by AMR-2"
    urgent = sim.add_order(urgent=True)
    assert sim.waiting[0] is urgent, "urgent task is not first in the queue"
    assert sim.cancel_order(urgent.id) and urgent not in sim.waiting
    print("manager controls: pin, pause/resume, urgent, cancel all work")


def test_three_roles(minutes=20, seed=1):
    """Step 4: putaway, picker and wrap robots keep pallets flowing, safely."""
    from ops import OpsSimulation
    sim = OpsSimulation(Warehouse("layouts/three-roles.json"), seed=seed)
    pinned = sim.add_pick_task(n_orders=2, robot="L-3", urgent=True)
    gap, stuck, battery = float("inf"), 0.0, 100.0
    while sim.time < minutes * 60:
        sim.step(0.05)
        for i, a in enumerate(sim.robots):
            stuck, battery = max(stuck, a.stuck), min(battery, a.battery)
            for b in sim.robots[i + 1:]:
                gap = min(gap, math.hypot(a.x - b.x, a.y - b.y))
    s = sim.stats()
    print(f"three roles, seed {seed}: {s['stored']} put away, {s['orders_picked']} orders picked "
          f"({s['tasks_done']} tasks, avg {s['avg_task_s']:.0f}s), {s['wrapped']} wrapped, "
          f"{s['shipped']} shipped; closest robots {gap:.2f}, longest stuck {stuck:.1f}s, "
          f"lowest battery {battery:.0f}%")
    assert gap >= 0.99, "two robots got closer than one cell"
    assert stuck < 20, "a robot was stuck for 20 s"
    assert battery > 0, "a robot ran its battery flat"
    assert s["stored"] > 0 and s["wrapped"] > 0 and s["shipped"] > 0, "a stage of the flow never ran"
    assert pinned.robot == "L-3" and pinned.done, "pinned task was not done by L-3"
    assert all(v >= 0 for v in sim.stock.values()), "stock went negative"
    assert all(sim.reserved[loc] <= sim.stock[loc] for loc in sim.stock), "promised more than we have"


def test_buffer():
    """Storage starts full: inbound pallets go to the buffer, then on to storage
    as soon as picking empties a location."""
    from ops import OpsSimulation
    sim = OpsSimulation(Warehouse("layouts/three-roles.json"), initial_fill=1.0,
                        cases_per_pallet=8, inbound_pallet_every_s=20)
    most = 0
    while sim.time < 15 * 60:
        sim.step(0.05)
        most = max(most, sim.stats()["in_buffer"])
    s = sim.stats()
    print(f"buffer: {s['buffered']} pallets parked in the buffer (up to {most} at once), "
          f"{s['stored']} reached storage later")
    assert s["buffered"] > 0, "nothing went to the buffer even though storage was full"
    assert s["stored"] > 0, "buffered pallets never moved on to storage"
    assert most <= len(sim.buffer), "more pallets in the buffer than buffer spots"


def test_overtake():
    """Step 5: a picker waits for the operator in a one-way lane. A robot behind it
    swings out into the other lane, passes, and pulls back in."""
    from ops import OpsSimulation
    sim = OpsSimulation(Warehouse("layouts/two-way.json"), pick_task_every_s=0, inbound_pallet_every_s=0)
    pickers = [r for r in sim.robots if r.role == "picker"]
    waiting, passer = pickers[0], pickers[1]

    def place(robot, cell):
        sim.traffic.release(robot, robot.at)
        robot.at, robot.came_from = cell, None
        robot.y, robot.x = map(float, cell)
        sim.traffic.reserve(robot, cell)

    place(waiting, (3, 6))
    waiting.paused = True  # standing still, as if the operator is picking
    place(passer, (0, 6))
    sim.send(passer, (4, 6))  # straight down the same southbound lane, past the waiting picker
    route = [passer.at]
    while sim.time < 20 and not (passer.arrived and passer.at == (4, 6)):
        sim.step(0.05)
        if passer.at != route[-1]:
            route.append(passer.at)
    print(f"overtake: {passer.name} drove {route} in {sim.time:.1f}s")
    assert passer.at == (4, 6), "the robot never got past"
    assert (2, 7) in route and (3, 7) in route, "it did not pass in the other lane"
    assert sim.time < 6, "it waited behind instead of passing"


def test_two_way(minutes=20, seed=1):
    from ops import OpsSimulation
    sim = OpsSimulation(Warehouse("layouts/two-way.json"), seed=seed)
    gap, stuck, battery = float("inf"), 0.0, 100.0
    while sim.time < minutes * 60:
        sim.step(0.05)
        for i, a in enumerate(sim.robots):
            stuck, battery = max(stuck, a.stuck), min(battery, a.battery)
            for b in sim.robots[i + 1:]:
                gap = min(gap, math.hypot(a.x - b.x, a.y - b.y))
    s = sim.stats()
    print(f"two-way, seed {seed}: {s['orders_picked']} orders picked, {s['wrapped']} wrapped, "
          f"closest robots {gap:.2f}, longest stuck {stuck:.1f}s, lowest battery {battery:.0f}%")
    assert gap >= 0.99 and stuck < 20 and battery > 0 and s["shipped"] > 0


def test_big(minutes=20):
    """The 1000-location warehouse from make_layout.py."""
    from ops import OpsSimulation
    wh = Warehouse("layouts/big.json")
    assert len(wh.rack_faces) == 1000 and len(wh.cells_of["B"]) == 300
    sim = OpsSimulation(wh)
    gap, battery = float("inf"), 100.0
    while sim.time < minutes * 60:
        sim.step(0.05)
        for i, a in enumerate(sim.robots):
            battery = min(battery, a.battery)
            for b in sim.robots[i + 1:]:
                gap = min(gap, math.hypot(a.x - b.x, a.y - b.y))
    s = sim.stats()
    stuck = max(r.stuck for r in sim.robots)
    print(f"big warehouse: {s['stored']} put away, {s['orders_picked']} orders picked, {s['wrapped']} wrapped, "
          f"closest robots {gap:.2f}, longest stuck {stuck:.1f}s, lowest battery {battery:.0f}%")
    assert gap >= 0.99 and stuck < 20 and battery > 0 and s["stored"] > 0 and s["wrapped"] > 0


def test_alerts():
    """A slow wrapper and full storage must raise the right alerts, and the heatmap fills."""
    from alerts import Monitor
    from ops import OpsSimulation
    sim = OpsSimulation(Warehouse("layouts/big.json"), wrap_seconds=90, initial_fill=1.0, pick_task_every_s=15)
    mon = Monitor(sim)
    while sim.time < 1000:
        sim.step(0.05)
        mon.update()
    text = " | ".join(a["text"] for a in mon.alerts())
    print("alerts:", text[:160], "...")
    assert "pre-wrap STP" in text and "Storage" in text and "buffer" in text
    assert mon.heatmap()["visits"], "no traffic recorded"


def test_layout_tools():
    """The layout editor's checks: a good layout passes, a walled-off one doesn't."""
    import layout_tools
    good = layout_tools.load("big.json")
    assert not layout_tools.check(good)["errors"]
    walled = dict(good, map=[row[:4] + "#" + row[5:] for row in good["map"]])  # racks cut off the inbound side
    res = layout_tools.check(walled)
    assert res["errors"] and res["unreachable"], "a wall of racks should make the docks unreachable"
    assert not layout_tools.save("Bad Name!", good)["ok"]
    print(f"layout tools: check OK, walled-off layout flags {len(res['unreachable'])} unreachable cells")


def test_orders():
    """Order management: import, cancel, re-prioritise, and follow orders to shipped."""
    from layout import Warehouse
    from ops import OpsSimulation
    sim = OpsSimulation(Warehouse("layouts/big.json"), seed=1)
    added, problems = sim.book.import_csv(
        "order_id,customer,sku,qty,priority,due_min\n"
        "U1,Acme,SKU-0042,3,urgent,15\nU1,Acme,SKU-0107,1,urgent,15\n"
        "L1,Bob,SKU-0300,1,low,120\nX1,Bob,SKU-0400,1,normal,60\nBAD,Bob,SKU-9999,1,normal,60\n")
    assert [o.id for o in added] == ["U1", "L1", "X1"] and len(problems) == 1, problems
    assert sim.book.cancel("X1") and sim.book.orders["X1"].status == "cancelled"
    assert sim.book.set_priority("L1", "high")
    while sim.time < 40 * 60:
        sim.step(0.05)
    u1 = sim.book.orders["U1"]
    assert u1.status == "shipped" and not u1.json(sim.time)["late"], u1
    order = list(u1.times)
    assert order == ["received", "queued", "picking", "on pre-wrap STP", "wrapping", "waiting for truck", "shipped"], order
    assert sim.book.orders["X1"].status == "cancelled"  # a cancelled order is never picked
    s = sim.book.summary()
    assert s["by_status"]["shipped"] > 50, s
    print(f"orders: U1 shipped at {u1.times['shipped']:.0f}s (due {u1.due:.0f}s); "
          f"{s['by_status']['shipped']} shipped in 40 min, {s['late']} late")


def test_assign():
    """Hand-assigned tasks: the chosen robot does them, in queue order, and bad ones are refused."""
    from layout import Warehouse
    from ops import OpsSimulation
    sim = OpsSimulation(Warehouse("layouts/big.json"), seed=1)
    assert sum(1 for p in sim.buffer.values() if p) == 120  # the big layout starts with 40% of the buffer full
    while sim.time < 30:
        sim.step(0.05)
    full = [c for c, p in sim.buffer.items() if p and c not in sim.claimed]
    empty = sim.empty_locations()
    a = sim.manual.add("putaway", full[0], empty[-1], "AP-3")
    b = sim.manual.add("putaway", full[1], None, "AP-3")
    assert sim.manual.move(b.id, -1)  # b first now
    for bad in (dict(kind="putaway", source=full[0]),  # already taken by task a
                dict(kind="wrap", source=full[2], robot="AP-1"),  # not a wrap robot
                dict(kind="putaway", source=full[2], dest=full[3])):  # buffer -> full buffer spot
        try:
            sim.manual.add(**bad)
            raise AssertionError(f"should refuse {bad}")
        except ValueError:
            pass
    c = sim.manual.add("putaway", full[4], None, "AP-3")
    assert sim.manual.cancel(c.id) and full[4] not in sim.claimed
    while sim.time < 600 and not (a.status == b.status == "done"):
        sim.step(0.05)
    assert a.status == b.status == "done" and a.ran_on == b.ran_on == "AP-3", (a, b)
    assert b.finished < a.finished, "moved-up task should be done first"
    assert sim.stock[empty[-1]] > 0 and sim.buffer[full[0]] is None
    n = sim.fill_buffer(1.0)
    assert all(sim.buffer.values()) and n > 0
    print(f"assign: AP-3 did {sim.place_name(b.source)} -> {sim.place_name(b.dest)}, then "
          f"{sim.place_name(a.source)} -> {sim.place_name(a.dest)}; fill buffer added {n}")


def test_palomat():
    """Pickers start each task at the palomat; emptied storage pallets go back to the drops."""
    from layout import Warehouse
    from ops import OpsSimulation
    sim = OpsSimulation(Warehouse("layouts/big.json"), seed=1)
    assert sim.palomat and len(sim.drops) == 4
    taken = 0
    start_stock = sim.palomat_stock + sum(sim.drops.values())
    while sim.time < 30 * 60:
        before = sim.palomat_stock
        sim.step(0.05)
        taken += max(0, before - sim.palomat_stock)
        for r in sim.robots:  # a picker never picks without a pallet on board
            if r.role == "picker" and r.label.startswith("waiting for operator"):
                assert r.carrying is not None, r.name
    tasks = len(sim.done_tasks) + len(sim.active_tasks)
    assert taken >= len(sim.done_tasks) > 20, (taken, len(sim.done_tasks))
    assert sim.count["empties"] > 5, sim.count["empties"]
    # an extraction assigned by hand goes to the chosen robot
    sim.cfg["max_empty_jobs"] = 0  # stop automatic extraction so one waits for us
    while not (sim.empties - sim.claimed):
        sim.step(0.05)
    loc = sorted(sim.empties - sim.claimed)[0]
    task = sim.manual.add("extract", loc, None, "AP-2", first=True)
    while task.status != "done" and sim.time < 60 * 60:
        sim.step(0.05)
    assert task.status == "done" and task.ran_on == "AP-2" and loc not in sim.empties, task
    assert any(e["loc"] == loc and e["manual"] for e in sim.extracted)
    for loc in sim.empties:  # a location holding an empty pallet is never offered for putaway
        assert loc not in sim.empty_locations()
    print(f"palomat: {taken} empty pallets handed out for {tasks} pick tasks, "
          f"{sim.count['empties']} emptied pallets returned, palomat now {sim.palomat_stock}")


def test_point_map():
    """Step 9: a generated LM/AP point map; robots must drive only along its paths."""
    import json, pointmap, tempfile
    from ops import OpsSimulation
    data = json.load(open("layouts/two-way.json"))
    data["points"], data["paths"] = pointmap.generate(data["map"])
    errors, _, _ = pointmap.check(data["map"], data["points"], data["paths"])
    assert not errors, errors
    assert any(p["type"] == "LM" for p in data["points"]) and any(p["type"] == "AP" for p in data["points"])
    data["operations"]["route_on_points"] = True
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(data, f)
    sim = OpsSimulation(Warehouse(f.name), seed=1)
    allowed = sim.wh.allowed
    last = {r.name: r.cell for r in sim.robots}
    while sim.time < 600:
        sim.step(0.1)
        for r in sim.robots:
            if r.cell != last[r.name]:
                assert r.cell in allowed.get(last[r.name], ()), f"{r.name} left the paths: {last[r.name]} -> {r.cell}"
                last[r.name] = r.cell
    assert sim.count["stored"] > 0 and len(sim.done_tasks) > 0, sim.count
    # a one-way path really is one-way
    a, b = data["points"][0], data["points"][1]
    one = pointmap.moves([a, b], [{"from": a["id"], "to": b["id"], "two_way": False}])
    assert tuple(b["cell"]) not in one or tuple(a["cell"]) not in one.get(tuple(b["cell"]), ())
    print(f"point map: {len(data['points'])} points, {len(data['paths'])} paths; in 10 min robots stored "
          f"{sim.count['stored']} pallets and finished {len(sim.done_tasks)} pick tasks on the paths")


def test_no_pallet():
    """Step 10: a pallet is taken away while an AP bot drives to it: the bot flags the place and moves on."""
    from ops import OpsSimulation
    sim = OpsSimulation(Warehouse("layouts/big.json"), seed=1)
    robot = None
    while sim.time < 300 and robot is None:
        sim.step(0.05)
        for r in sim.robots:
            if r.job and r.job.kind == "putaway" and r.job.index == 0 and r.state == "job_go":
                task = sim.robot_task(r)
                assert task["from"] == sim.place_name(r.job.stop.cell) and task["to"].startswith(("S", "BUF")), task
                cell, robot = r.job.stop.cell, r
                assert sim.remove_pallet(cell)
                break
    assert robot is not None, "no putaway task started"
    while sim.time < 400 and not sim.exceptions:
        sim.step(0.05)
    ex = sim.exceptions[-1]
    assert ex["robot"] == robot.name and ex["cell"] == cell and ex["reason"] == "no pallet found", ex
    assert cell not in sim.claimed
    start = sim.time
    while sim.time < start + 60 and robot.job is None:
        sim.step(0.05)
    assert robot.job is not None, f"{robot.name} did not take a next task"
    print(f"no pallet: {robot.name} found nothing at {ex['place']}, flagged it and took a new "
          f"{robot.job.kind} task {sim.robot_task(robot)['from']} -> {sim.robot_task(robot)['to']}")


def test_shifts():
    """Step 11: shift plan, a break where no new work starts and robots charge, a shift report at handover."""
    from ops import OpsSimulation
    plan = [{"name": "A", "start": "06:00", "end": "06:20", "break_start": "06:08", "break_min": 4},
            {"name": "B", "start": "06:20", "end": "06:00", "break_start": "07:00", "break_min": 10}]
    sim = OpsSimulation(Warehouse("layouts/big.json"), seed=1, shifts=plan)
    started_on_break = 0
    jobs = {r.name: r.job for r in sim.robots}
    while sim.time < 25 * 60:
        sim.step(0.1)
        for r in sim.robots:
            if r.job is not None and r.job is not jobs[r.name] and sim.shifts.on_break() and not r.job.manual:
                started_on_break += 1
            jobs[r.name] = r.job
    assert started_on_break == 0, f"{started_on_break} jobs started during the break"
    rep = sim.shifts.reports[-1]
    assert rep.name == "A" and sim.shifts.current.name == "B", (rep.name, sim.shifts.current.name)
    j = sim.shifts.report_json(rep)
    assert j["from"] == "06:00" and j["to"] == "06:20" and j["pick_tasks"] > 0, j
    try:
        sim.shifts.set_shifts([{"name": "X", "start": "06:00", "end": "06:00"}])
        raise AssertionError("a zero-length shift was accepted")
    except ValueError:
        pass
    print(f"shifts: shift A 06:00-06:20 did {j['pick_tasks']} pick tasks, {j['stored']} put away; "
          f"no job started in its break; now {sim.shifts.json()['clock']} on shift B")


def test_fleet_api():
    """Step 11b: the fleet server API: tasks in, missions and events out."""
    import dashboard, fleet_api
    fleet = dashboard.Fleet("layouts/three-roles.json")
    api = fleet_api.FleetAPI(fleet)
    code, data = api.route("GET", ["robots"], {}, {})
    assert code == 200 and len(data["robots"]) == len(fleet.sim.robots)
    code, task = api.route("POST", ["tasks"], {}, {"type": "pick", "orders": 2})
    assert code == 200 and task["id"].startswith("P"), task
    code, bad = api.route("POST", ["tasks"], {}, {"type": "fly"})
    assert code == 400
    for _ in range(600):
        fleet.sim.step(0.1)
        fleet.events.poll(fleet.sim)
    code, ev = api.route("GET", ["events"], {"since": "0"}, {})
    kinds = {e["type"] for e in ev["events"]}
    assert "mission_sent" in kinds, kinds
    busy = next(r for r in fleet.sim.robots if r.job)
    code, m = api.route("GET", ["robots", busy.name, "mission"], {}, {})
    assert code == 200 and m["steps"] and m["steps"][0]["action"] == "move", m
    code, t = api.route("GET", ["tasks", task["id"]], {}, {})
    assert code == 200 and t["status"] != "waiting", t
    assert api.route("GET", ["robots", "nobody"], {}, {})[0] == 404
    print(f"fleet API: {len(ev['events'])} events in 60 s ({', '.join(sorted(kinds))}); "
          f"{busy.name} mission {m['source']} -> {m['dest']} in {len(m['steps'])} steps; task {task['id']} {t['status']}")


if __name__ == "__main__":
    test_fleet_api()
    test_shifts()
    test_no_pallet()
    test_point_map()
    test_palomat()
    test_assign()
    test_orders()
    test_layout_tools()
    test_alerts()
    test_big()
    test_overtake()
    test_two_way()
    test_manager_controls()
    test_buffer()
    for seed in (1, 2):
        test_three_roles(seed=seed)
    for seed in (1, 2, 3):
        sim, gap, wait, battery = run(seed=seed)
        s = sim.stats()
        print(f"seed {seed}: {s['done']} orders done, {s['per_min']:.1f}/min, "
              f"avg {s['avg_order_s']:.1f}s, {s['charges']} charges, closest robots {gap:.2f} cells, "
              f"longest stuck {wait:.1f}s, lowest battery {battery:.0f}%")
        assert gap >= 0.99, "two robots got closer than one cell"
        assert wait < 20, "a robot was stuck for 20 s (deadlock?)"
        assert battery > 0, "a robot ran its battery flat"
        assert s["done"] > 60, "the fleet finished too few orders"
    print("all checks passed")
