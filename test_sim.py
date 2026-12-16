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
    pinned = sim.add_pick_task(n_orders=2, robot="PICK-3", urgent=True)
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
    assert pinned.robot == "PICK-3" and pinned.done, "pinned task was not done by PICK-3"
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
    waiting, passer = sim.robots[3], sim.robots[4]  # PICK-1, PICK-2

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


if __name__ == "__main__":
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
