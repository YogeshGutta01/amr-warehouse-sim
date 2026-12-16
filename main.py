"""Step 2: watch a fleet of robots work through a stream of orders.

Run:  python main.py
  click a light cell   add an order to pick an item there
  space                pause / resume
  up / down            speed the simulation up or slow it down

All the fleet logic is in sim.py; this file only draws it.
"""
import sys

import pygame

from layout import Warehouse
from sim import LOW_BATTERY, Simulation

CELL = 40  # pixels per grid cell
HUD = 90  # pixels of text under the map
COLORS = {
    ".": (235, 235, 235),
    "S": (215, 225, 240),
    "#": (120, 90, 60),
    "P": (90, 170, 90),
    "C": (230, 190, 60),
}


def center(cell):
    r, c = cell
    return (c * CELL + CELL / 2, r * CELL + CELL / 2)


def draw(screen, sim, font, small, speed, paused):
    wh = sim.wh
    for r in range(wh.rows):
        for c in range(wh.cols):
            ch = wh.grid[r][c]
            rect = pygame.Rect(c * CELL, r * CELL, CELL, CELL)
            pygame.draw.rect(screen, COLORS.get(ch, (200, 200, 200)), rect)
            pygame.draw.rect(screen, (200, 200, 200), rect, 1)
            if ch in "PC":
                screen.blit(font.render(ch, True, (0, 0, 0)), rect.move(14, 10))

    # orders waiting for a robot: grey boxes; orders in progress: robot-colored boxes
    for order in sim.waiting:
        x, y = center(order.pickup)
        pygame.draw.rect(screen, (60, 60, 60), (x - 7, y - 7, 14, 14), 2)
    for robot in sim.robots:
        if robot.order and robot.state in ("to_pickup", "loading"):
            x, y = center(robot.order.pickup)
            pygame.draw.rect(screen, robot.color, (x - 7, y - 7, 14, 14), 3)

    for robot in sim.robots:
        here = (robot.x * CELL + CELL / 2, robot.y * CELL + CELL / 2)
        cells = ([robot.next] if robot.next else []) + robot.path
        if cells:
            pygame.draw.lines(screen, robot.color, False, [here] + [center(c) for c in cells], 2)
        pygame.draw.circle(screen, robot.color, (int(here[0]), int(here[1])), CELL // 2 - 4)
        if robot.state in ("to_drop", "unloading"):  # carrying an item
            pygame.draw.rect(screen, (240, 220, 150), (here[0] - 6, here[1] - 6, 12, 12))
        # battery bar above the robot
        w = CELL - 10
        bx, by = here[0] - w / 2, here[1] - CELL / 2 - 1
        pygame.draw.rect(screen, (60, 60, 60), (bx, by, w, 4))
        bar = (200, 60, 60) if robot.battery < LOW_BATTERY else (60, 180, 80)
        pygame.draw.rect(screen, bar, (bx, by, w * robot.battery / 100, 4))

    s = sim.stats()
    y0 = wh.rows * CELL + 6
    line = (f"t={s['time']:.0f}s  x{speed:g}{'  PAUSED' if paused else ''}   "
            f"done {s['done']}  ({s['per_min']:.1f}/min, avg {s['avg_order_s']:.1f}s)   "
            f"waiting {s['waiting']}   charges {s['charges']}")
    screen.blit(font.render(line, True, (0, 0, 0)), (8, y0))
    for i, robot in enumerate(sim.robots):
        txt = f"{robot.name}: {robot.state}  {robot.battery:.0f}%"
        x = 8 + (i % 4) * (wh.cols * CELL // 4)
        screen.blit(small.render(txt, True, robot.color), (x, y0 + 30 + (i // 4) * 22))


def main(layout_path="warehouse.json", max_frames=None, screenshot=None, warmup=0.0):
    wh = Warehouse(layout_path)
    sim = Simulation(wh)
    while sim.time < warmup:  # optional: run ahead before showing anything
        sim.step(0.05)

    pygame.init()
    screen = pygame.display.set_mode((wh.cols * CELL, wh.rows * CELL + HUD))
    pygame.display.set_caption(f"{wh.name}: fleet of {len(sim.robots)}")
    font = pygame.font.SysFont(None, 26)
    small = pygame.font.SysFont(None, 22)
    clock = pygame.time.Clock()
    speed, paused = 1.0, False

    frame = 0
    while max_frames is None or frame < max_frames:
        dt = clock.tick(60) / 1000
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                return sim
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_SPACE:
                    paused = not paused
                elif event.key == pygame.K_UP:
                    speed = min(speed * 2, 16)
                elif event.key == pygame.K_DOWN:
                    speed = max(speed / 2, 0.25)
            if event.type == pygame.MOUSEBUTTONDOWN:
                cell = (event.pos[1] // CELL, event.pos[0] // CELL)
                if wh.in_bounds(cell) and wh.grid[cell[0]][cell[1]] == ".":
                    sim.add_order(pickup=cell)
        if not paused:
            # big steps make robots jump, so split a fast-forwarded frame into small ones
            remaining = dt * speed
            while remaining > 1e-9:
                step = min(remaining, 0.05)
                sim.step(step)
                remaining -= step

        screen.fill((255, 255, 255))
        draw(screen, sim, font, small, speed, paused)
        pygame.display.flip()
        frame += 1
    if screenshot:
        pygame.image.save(screen, screenshot)
    pygame.quit()
    return sim


if __name__ == "__main__":
    main(*sys.argv[1:2])
