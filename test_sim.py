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


if __name__ == "__main__":
    test_manager_controls()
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
