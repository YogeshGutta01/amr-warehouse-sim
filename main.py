"""Step 1: draw the warehouse and drive one robot between stations.

Run:  python main.py            (opens a window)
Click any free cell to send the robot there. Otherwise it visits the
pick stations and chargers in a loop.
"""
import itertools
import sys

import pygame

from layout import Warehouse
from robot import Robot

CELL = 40  # pixels per grid cell
COLORS = {
    ".": (235, 235, 235),
    "S": (235, 235, 235),
    "#": (120, 90, 60),
    "P": (90, 170, 90),
    "C": (230, 190, 60),
}


def draw(screen, wh, robot, font):
    for r in range(wh.rows):
        for c in range(wh.cols):
            ch = wh.grid[r][c]
            rect = pygame.Rect(c * CELL, r * CELL, CELL, CELL)
            pygame.draw.rect(screen, COLORS.get(ch, (200, 200, 200)), rect)
            pygame.draw.rect(screen, (200, 200, 200), rect, 1)
            if ch in "PC":
                screen.blit(font.render(ch, True, (0, 0, 0)), rect.move(14, 10))
    # planned path
    pts = [(robot.x * CELL + CELL / 2, robot.y * CELL + CELL / 2)]
    pts += [(c * CELL + CELL / 2, r * CELL + CELL / 2) for r, c in robot.path]
    if len(pts) > 1:
        pygame.draw.lines(screen, (60, 120, 220), False, pts, 3)
    # robot
    center = (int(robot.x * CELL + CELL / 2), int(robot.y * CELL + CELL / 2))
    pygame.draw.circle(screen, (40, 80, 200), center, CELL // 2 - 4)
    info = f"{robot.name}  distance: {robot.distance:.1f} cells"
    screen.blit(font.render(info, True, (0, 0, 0)), (8, wh.rows * CELL + 8))


def main(layout_path="warehouse.json", max_frames=None):
    wh = Warehouse(layout_path)
    robot = Robot("AMR-1", wh.cells_of["S"][0])
    tour = itertools.cycle(wh.cells_of["P"] + wh.cells_of["C"])

    pygame.init()
    screen = pygame.display.set_mode((wh.cols * CELL, wh.rows * CELL + 40))
    pygame.display.set_caption(wh.name)
    font = pygame.font.SysFont(None, 26)
    clock = pygame.time.Clock()

    frame = 0
    while max_frames is None or frame < max_frames:
        dt = clock.tick(60) / 1000  # seconds since last frame
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                return robot
            if event.type == pygame.MOUSEBUTTONDOWN:
                cell = (event.pos[1] // CELL, event.pos[0] // CELL)
                if wh.in_bounds(cell) and wh.is_free(cell):
                    robot.go_to(wh, cell)
        if robot.idle:
            robot.go_to(wh, next(tour))
        robot.update(dt)

        screen.fill((255, 255, 255))
        draw(screen, wh, robot, font)
        pygame.display.flip()
        frame += 1
    pygame.quit()
    return robot


if __name__ == "__main__":
    main(*sys.argv[1:2])
