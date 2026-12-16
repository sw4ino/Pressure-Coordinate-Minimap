"""Works out where a saved room really is, by comparing the path walked with its walls and doors."""

from __future__ import annotations

import math
from typing import List, Optional, Sequence, Tuple

import numpy as np

from room_mapper.library import XZ, Door, Room

OPEN_DISTANCE = 11.5  # studs from a doorway when its door opens and Pressure logs the room behind it
OPEN_SLACK = 2.0  # how much that varies
CLEARANCE = 0.4  # studs the middle of your character always stays from a wall
MAX_POINTS = 90
SLIDE = 4.0  # studs a joined room may be moved to fit your path

THROUGH_WALL = 0.5  # cost for each stud a point is on the wrong side of a wall
DOOR_FAR = 1.0  # cost for each stud a door is further from where it opened than it should be
MOVED = 0.7  # cost for each stud moved away from the join


class Fitter:
    """Scores positions of one room, at one rotation at a time."""

    def __init__(self, room: Room) -> None:
        lines = list(room.walls) + [shape + shape[:1] for shape in room.obstacles]
        sides = [(a, b) for line in lines for a, b in zip(line, line[1:]) if a != b]
        self.a = np.array([s[0] for s in sides], float).reshape(-1, 2)
        self.b = np.array([s[1] for s in sides], float).reshape(-1, 2)
        self.outlines = [np.array(w, float) for w in room.walls if len(w) > 3 and w[0] == w[-1]]
        self.blocks = [np.array(o + o[:1], float) for o in room.obstacles]
        self.doorways = np.array([room.doorway(d) for d in room.doors], float).reshape(-1, 2)
        self.inward = np.array([room.inward(d) for d in room.doors], float).reshape(-1, 2)

    @staticmethod
    def _inside(shape: np.ndarray, p: np.ndarray) -> np.ndarray:
        x, z = p[:, 0:1], p[:, 1:2]
        ax, az, bx, bz = shape[:-1, 0], shape[:-1, 1], shape[1:, 0], shape[1:, 1]
        spans = (az > z) != (bz > z)
        with np.errstate(divide="ignore", invalid="ignore"):
            at = (bx - ax) * (z - az) / (bz - az) + ax
        return ((spans & (x < at)).sum(axis=1) % 2) == 1

    def wrong(self, points: np.ndarray) -> np.ndarray:
        """How far each room-local point is on the wrong side of the walls, in studs."""
        if not len(self.a):
            return np.zeros(len(points))
        side = self.b - self.a
        size = (side**2).sum(axis=1)
        offset = points[:, None, :] - self.a[None, :, :]
        t = np.clip((offset * side[None]).sum(axis=2) / size, 0, 1)
        gap = np.sqrt(((offset - t[:, :, None] * side[None]) ** 2).sum(axis=2)).min(axis=1)
        if self.outlines:
            inside = np.zeros(len(points), bool)
            for shape in self.outlines:
                inside |= self._inside(shape, points)
            for shape in self.blocks:
                inside &= ~self._inside(shape, points)
            gap = np.where(inside, gap, -gap)
        out = np.clip(CLEARANCE - gap, 0, 5)
        # Doors open before you reach them, so part of the path is still in the room next door.
        for at, inward in zip(self.doorways, self.inward):
            away = points - at
            ahead = away @ inward
            out[(ahead < 1.5) & ((away**2).sum(axis=1) < 225)] = 0
        return out

    def cost(self, path: np.ndarray, opened: np.ndarray, moves: np.ndarray) -> np.ndarray:
        """For each move of the room: how badly the path and the places where doors opened fit it."""
        count, n = len(moves), len(path)
        total = np.zeros(count)
        if n:
            points = (path[None] - moves[:, None]).reshape(-1, 2)
            total += self.wrong(points).reshape(count, n).sum(axis=1) * THROUGH_WALL
        if len(opened) and len(self.doorways):
            gaps = opened[None, :, None] - moves[:, None, None] - self.doorways[None, None]
            near = np.sqrt((gaps**2).sum(axis=3)).min(axis=2)
            total += np.clip(near - OPEN_DISTANCE - OPEN_SLACK, 0, 2.5).sum(axis=1) * DOOR_FAR
        return total

    def slide(self, path: np.ndarray, opened: np.ndarray) -> Tuple[XZ, float]:
        """The smallest move that makes the path fit, and what it still costs."""
        best, cost = np.zeros(2), 0.0
        for reach, step in ((SLIDE, 1.0), (0.75, 0.25)):
            steps = np.arange(-reach, reach + step / 2, step)
            moves = best + np.array([(x, z) for x in steps for z in steps])
            costs = self.cost(path, opened, moves) + MOVED * np.sqrt((moves**2).sum(axis=1))
            i = int(np.argmin(costs))
            best, cost = moves[i], float(costs[i])
        return (float(best[0]), float(best[1])), cost


def thinned(points: Sequence[XZ]) -> List[XZ]:
    step = max(1, math.ceil(len(points) / MAX_POINTS))
    return list(points[::step])


def crossed(path: Sequence[XZ], door: Door, doorway: XZ, reach: float = 3.0) -> Optional[int]:
    """Where in the path the doorway was walked through, if it was."""
    width = math.dist(door.a, door.b) or 1.0
    ux, uz = (door.b[0] - door.a[0]) / width, (door.b[1] - door.a[1]) / width
    place = lambda p: ((p[0] - doorway[0]) * ux + (p[1] - doorway[1]) * uz, (p[1] - doorway[1]) * ux - (p[0] - doorway[0]) * uz)
    local = [place(p) for p in path]
    for i, ((along, side), (along2, side2)) in enumerate(zip(local, local[1:])):
        if (side > 0) != (side2 > 0) and math.dist(path[i], path[i + 1]) < 25:
            t = side / (side - side2)
            if abs(along + (along2 - along) * t) <= width / 2 + reach:
                return i + 1
    return None
